"""Asking questions about a finished review: business/use_cases/chat.py over HTTP."""

import json

from fastapi import APIRouter, Body, Response
from fastapi.responses import StreamingResponse

from business.chat.agent import Answer
from business.use_cases.chat import answer_question, chat_thread, prepare_question, recording, store_turn
from presentation.http_errors import http_errors
from shared.config import get_setting
from shared.logger import get_logger

router = APIRouter(prefix="/projects", tags=["chat"])

logger = get_logger(__name__)


@router.get("/{project_id}/reviews/{task_id}/chat")
async def thread(project_id: str, task_id: str) -> dict:
    """Everything asked about this review so far."""
    settings = get_setting()

    with http_errors(f"task {task_id}"):
        stored = await chat_thread(project_id, task_id, settings)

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
        asked = await prepare_question(project_id, task_id, question, settings)
        answer = Answer()
        async for _ in answer_question(asked, answer, settings):
            pass
        turn, count = await store_turn(asked, answer, spoken, question_audio, settings)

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
        asked = await prepare_question(project_id, task_id, question, settings)

    async def events():
        answer = Answer()

        try:
            async for kind, text in answer_question(asked, answer, settings):
                yield _event(kind, {"text": text})
        except Exception as exc:
            logger.exception("[task %s] the answer failed midway", task_id)
            yield _event("error", {"detail": f"the answer stopped: {exc}"})
            return

        turn, count = await store_turn(asked, answer, spoken, question_audio, settings)

        yield _event("turn", {"turn": turn.to_dict(), "turn_count": count})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        # a proxy that buffers this would undo the point of streaming it
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


def _event(name: str, payload: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(payload)}\n\n"


@router.get("/{project_id}/reviews/{task_id}/audio/{turn}/{kind}")
async def audio(project_id: str, task_id: str, turn: int, kind: str) -> Response:
    """
    Plays back a recording that was kept: a question as it was asked, or an
    answer as it was read out. Saves synthesising the same answer twice.
    """
    settings = get_setting()

    with http_errors(f"task {task_id}"):
        content, media_type = await recording(project_id, task_id, turn, kind, settings)

    return Response(content=content, media_type=media_type)
