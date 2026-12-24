"""
Asking questions about a finished review.

Not a Temporal workflow: a chat turn is interactive, and its history has no
business in a workflow history. It reads the advice and the document text back
from the bucket, which is also why chat is offered on project reviews only —
a review outside a project has no durable home to read from.
"""

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass

from fastapi import APIRouter, Body, HTTPException, Response
from fastapi.responses import StreamingResponse

from business.chat.agent import Answer, answer_with_tools, opening
from business.chat.library import Library
from business.chat.review_context import ReviewContext, load_context
from business.chat.tools import Toolbox
from business.prompts import get_prompt
from business.search.pages import render_pages, select_pages
from data.clients.llm import get_llm
from data.storage.audio_store import ANSWER, QUESTION, read_audio
from data.storage.chat_store import append_turn, read_thread
from data.storage.projects import get_project, list_reviews, read_review
from presentation.http_errors import http_errors
from shared import tracing
from shared.config import get_setting
from shared.enums.PromptName import PromptName
from shared.exceptions.llm import ToolsNotSupportedError
from shared.exceptions.storage import ObjectNotFoundError
from shared.exceptions.validation import ValidationError
from shared.logger import get_logger
from shared.schemas.chat import ChatThread, ChatTurn

router = APIRouter(prefix="/projects", tags=["chat"])

logger = get_logger(__name__)

MAX_QUESTION_LENGTH = 2000


@router.get("/{project_id}/reviews/{task_id}/chat")
async def thread(project_id: str, task_id: str) -> dict:
    """Everything asked about this review so far."""
    settings = get_setting()

    with http_errors(f"task {task_id}"):
        await _load_review(project_id, task_id, settings)
        stored = await asyncio.to_thread(read_thread, project_id, task_id, settings)

    return stored.to_dict()


@router.post("/{project_id}/reviews/{task_id}/chat")
async def ask(
    project_id: str,
    task_id: str,
    question: str = Body(..., embed=True),
    spoken: bool = Body(False, embed=True),
    question_audio: str = Body("", embed=True),
) -> dict:
    """
    Answers one question and appends it to the review's thread.

    The model looks things up in the project's contracts first, and the pages it
    cites are checked against the pages it was actually given.
    """
    settings = get_setting()

    with http_errors(f"task {task_id}"):
        asked = await _prepare(project_id, task_id, question, settings)
        answer = Answer()
        async for _ in _answer(asked, answer, settings):
            pass
        turn, count = await _store(asked, answer, spoken, question_audio, settings)

    return {"task_id": task_id, "project_id": project_id, "turn": turn.to_dict(), "turn_count": count}


@router.post("/{project_id}/reviews/{task_id}/chat/stream")
async def ask_streaming(
    project_id: str,
    task_id: str,
    question: str = Body(..., embed=True),
    spoken: bool = Body(False, embed=True),
    question_audio: str = Body("", embed=True),
) -> StreamingResponse:
    """
    The same answer as POST .../chat, sent as it is written.

    Server-sent events: `status` says what is about to be looked up, and that any
    text shown so far was not the answer; `step` says what was found; `delta` carries text; `turn` closes with
    the stored turn — citations, timestamp, its index in the thread — and
    `error` carries a failure that happened after the stream had already
    started, when the status code has long since been sent.
    """
    settings = get_setting()

    # everything that can fail cleanly is done before the response starts, so
    # a 404 or a 409 is still a status code rather than an error event
    with http_errors(f"task {task_id}"):
        asked = await _prepare(project_id, task_id, question, settings)

    async def events():
        answer = Answer()

        try:
            async for kind, text in _answer(asked, answer, settings):
                yield _event(kind, {"text": text})
        except Exception as exc:
            logger.exception("[task %s] the answer failed midway", task_id)
            yield _event("error", {"detail": f"the answer stopped: {exc}"})
            return

        turn, count = await _store(asked, answer, spoken, question_audio, settings)

        yield _event("turn", {"turn": turn.to_dict(), "turn_count": count})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        # a proxy that buffers this would undo the point of streaming it
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@dataclass(frozen=True)
class _Asked:
    """A question that may be answered: everything about it was found."""

    question: str
    project_id: str
    task_id: str
    context: ReviewContext
    library: Library
    thread: ChatThread


async def _prepare(project_id: str, task_id: str, question: str, settings) -> _Asked:
    question = _checked(question)
    review = await _load_review(project_id, task_id, settings)
    context, thread, reviews = await asyncio.gather(
        load_context(project_id, task_id, review.pdf_keys, settings),
        asyncio.to_thread(read_thread, project_id, task_id, settings),
        asyncio.to_thread(list_reviews, project_id, settings),
    )

    if not context.advice:
        raise HTTPException(status_code=409, detail=f"no advice is stored for {task_id} yet; the review may still be running")

    return _Asked(question, project_id, task_id, context, Library(project_id, reviews, task_id, settings), thread)


async def _answer(asked: _Asked, answer: Answer, settings) -> AsyncIterator[tuple[str, str]]:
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


async def _answer_without_tools(llm, asked: _Asked, answer: Answer, settings) -> AsyncIterator[tuple[str, str]]:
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


async def _store(asked: _Asked, answer: Answer, spoken: bool, question_audio: str, settings) -> tuple[ChatTurn, int]:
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


def _event(name: str, payload: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(payload)}\n\n"


@router.get("/{project_id}/reviews/{task_id}/audio/{turn}/{kind}")
async def audio(project_id: str, task_id: str, turn: int, kind: str) -> Response:
    """
    Plays back a recording that was kept: a question as it was asked, or an
    answer as it was read out. Saves synthesising the same answer twice.
    """
    settings = get_setting()

    if kind not in (QUESTION, ANSWER):
        raise HTTPException(status_code=404, detail=f"audio is either a {QUESTION} or an {ANSWER}")

    with http_errors(f"task {task_id}"):
        try:
            audio, media_type = await asyncio.to_thread(read_audio, project_id, task_id, turn, kind, settings)
        except ObjectNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"no {kind} audio stored for turn {turn}") from exc

    return Response(content=audio, media_type=media_type)


def _checked(question: str) -> str:
    """A question worth sending to the model."""
    question = (question or "").strip()

    if not question:
        raise ValidationError("a question cannot be empty")
    if len(question) > MAX_QUESTION_LENGTH:
        raise ValidationError(f"a question is at most {MAX_QUESTION_LENGTH} characters")

    return question


async def _load_review(project_id: str, task_id: str, settings):
    """
    The review record, or a 404.

    Fetched by key rather than by listing the project's reviews and searching
    them: this runs on every question, and listing costs a request per review.
    """
    review = await asyncio.to_thread(read_review, project_id, task_id, settings)

    if review is not None:
        return review

    # no record: either the project does not exist, or the review does not
    try:
        await asyncio.to_thread(get_project, project_id, settings)
    except ObjectNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"no such project: {project_id}") from exc

    raise HTTPException(status_code=404, detail=f"no such review in {project_id}: {task_id}")
