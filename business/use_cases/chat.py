"""
Asking about a finished review, and keeping what was asked.

Not a Temporal workflow: a chat turn is interactive, and its history has no
business in a workflow history. It reads the advice and the document text back
from the bucket, which is also why chat is offered on project reviews only —
a review outside a project has no durable home to read from.
"""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass

from business.chat.agent import Answer, answer_with_tools, opening
from business.chat.library import Library
from business.chat.review_context import ReviewContext, load_context
from business.chat.tools import Toolbox
from business.prompts import get_prompt
from business.search.pages import render_pages, select_pages
from business.use_cases.projects import open_review
from data.clients.llm import get_llm
from data.storage.audio_store import ANSWER, QUESTION, read_audio
from data.storage.chat_store import append_turn, read_thread
from data.storage.projects import list_reviews
from shared import tracing
from shared.config import Settings
from shared.enums.PromptName import PromptName
from shared.exceptions.llm import ToolsNotSupportedError
from shared.exceptions.request import ConflictError, NotFoundError
from shared.exceptions.storage import ObjectNotFoundError
from shared.exceptions.validation import ValidationError
from shared.logger import get_logger
from shared.schemas.chat import ChatThread, ChatTurn

logger = get_logger(__name__)

MAX_QUESTION_LENGTH = 2000


async def chat_thread(project_id: str, task_id: str, settings: Settings) -> ChatThread:
    """Everything asked about this review so far."""
    await open_review(project_id, task_id, settings)

    return await asyncio.to_thread(read_thread, project_id, task_id, settings)


@dataclass(frozen=True)
class Asked:
    """A question that may be answered: everything about it was found."""

    question: str
    project_id: str
    task_id: str
    context: ReviewContext
    library: Library
    thread: ChatThread


async def prepare_question(project_id: str, task_id: str, question: str, settings: Settings) -> Asked:
    """Everything that can fail before a word is written: the question, the review, its advice."""
    question = _checked(question)
    review = await open_review(project_id, task_id, settings)
    context, thread, reviews = await asyncio.gather(
        load_context(project_id, task_id, review.pdf_keys, settings),
        asyncio.to_thread(read_thread, project_id, task_id, settings),
        asyncio.to_thread(list_reviews, project_id, settings),
    )

    if not context.advice:
        raise ConflictError(f"no advice is stored for {task_id} yet; the review may still be running")

    return Asked(question, project_id, task_id, context, Library(project_id, reviews, task_id, settings), thread)


async def answer_question(asked: Asked, answer: Answer, settings: Settings) -> AsyncIterator[tuple[str, str]]:
    """Fills in `answer`, yielding its steps and its text as they come."""
    llm = get_llm()

    with tracing.step("question", asked.task_id, own_trace=True, project=asked.project_id):
        try:
            messages = await asyncio.to_thread(opening, asked.library, asked.thread.turns, asked.question)
            async for event in answer_with_tools(llm, Toolbox(asked.library, settings), messages, answer, asked.task_id):
                yield event
        except ToolsNotSupportedError as exc:
            logger.info("[task %s] answering without tools: %s", asked.task_id, exc)
            async for event in _answer_without_tools(llm, asked, answer, settings):
                yield event


async def _answer_without_tools(llm, asked: Asked, answer: Answer, settings: Settings) -> AsyncIterator[tuple[str, str]]:
    """
    For a model that cannot call tools: the pages that match, chosen here, in one prompt.

    It sees this review only, and gets one look.
    """
    pages = select_pages(asked.context.documents, asked.question, settings.chat_context_characters)
    answer.pages = [(page.pdf_key, page.number) for page in pages]
    written = []

    async for chunk in llm.stream(
        get_prompt(PromptName.REVIEW_CHAT),
        document_count=len(asked.context.advice),
        advice="\n\n".join(asked.context.advice),
        pages=render_pages(pages),
        history=asked.thread.render(),
        question=asked.question,
    ):
        written.append(chunk)
        yield "delta", chunk

    answer.text = "".join(written).strip()


async def store_turn(asked: Asked, answer: Answer, spoken: bool, question_audio: str, settings: Settings) -> tuple[ChatTurn, int]:
    """Adds the finished turn to the thread. Returns it, and how many turns there are now."""
    turn = ChatTurn(
        question=asked.question,
        answer=answer.text,
        # without tools the pages were chosen here, and all of them were read
        citations=answer.citations(asked.library) if answer.steps else [f"{key} p. {number}" for key, number in answer.pages],
        steps=answer.steps,
        unread_pages=answer.unread_pages(),
        spoken=spoken,
        question_audio=question_audio,
    )
    stored = await asyncio.to_thread(append_turn, asked.project_id, asked.task_id, turn, settings)
    logger.info("[task %s] answered in project %s after %d lookup(s)", asked.task_id, asked.project_id, len(answer.steps))

    return turn, len(stored.turns)


def _checked(question: str) -> str:
    """A question worth sending to the model."""
    question = (question or "").strip()

    if not question:
        raise ValidationError("a question cannot be empty")
    if len(question) > MAX_QUESTION_LENGTH:
        raise ValidationError(f"a question is at most {MAX_QUESTION_LENGTH} characters")

    return question


async def recording(project_id: str, task_id: str, turn: int, kind: str, settings: Settings) -> tuple[bytes, str]:
    """A recording that was kept, and its media type."""
    if kind not in (QUESTION, ANSWER):
        raise NotFoundError(f"audio is either a {QUESTION} or an {ANSWER}")

    try:
        return await asyncio.to_thread(read_audio, project_id, task_id, turn, kind, settings)
    except ObjectNotFoundError as exc:
        raise NotFoundError(f"no {kind} audio stored for turn {turn}") from exc
