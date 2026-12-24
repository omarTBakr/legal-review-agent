"""
Speech in and out.

Thin proxies to the voice service, which runs as its own process with its own
dependencies and a GPU. Going through the API means the browser never has to
reach the GPU box itself, and the models can move without the UI knowing.
"""

import base64

from fastapi import APIRouter, Body, File, Form, Request, Response, UploadFile
from fastapi.responses import JSONResponse

from business.use_cases.voice import speak_answer, transcribe_question, word_timings
from presentation.http_errors import http_errors
from shared.config import get_setting

router = APIRouter(prefix="/voice", tags=["voice"])


@router.post("/transcribe")
async def transcribe(
    audio: UploadFile = File(...),
    language: str = Form(""),
    project_id: str = Form(""),
    task_id: str = Form(""),
    turn: int = Form(-1),
) -> dict:
    """
    Turns a recorded question into text. The browser sends 16 kHz mono WAV.

    With a project, a review and a turn number, the recording is kept in the
    bucket beside that thread; without them it is transcribed and dropped.
    """
    settings = get_setting()

    with http_errors("a transcription"):
        text, key = await transcribe_question(await audio.read(), settings, language, project_id, task_id, turn)

    return {"text": text, "audio_key": key}


@router.post("/speak")
async def speak(
    request: Request,
    text: str = Body(..., embed=True),
    voice: str = Body("", embed=True),
    language: str = Body("", embed=True),
    project_id: str = Body("", embed=True),
    task_id: str = Body("", embed=True),
    turn: int = Body(-1, embed=True),
) -> Response:
    """
    Reads an answer aloud, as a WAV the browser can play.

    Ask for `application/json` and the audio comes back base64-encoded with the
    time each word is spoken, which is what the page follows to highlight the
    word being read. Everything else gets the WAV alone.

    With a project, a review and a turn number, the audio and its timings are
    kept, so playing it again later costs nothing and still follows along.
    """
    settings = get_setting()

    with http_errors("a synthesis"):
        audio, words, media_type = await speak_answer(text, settings, voice, language, project_id, task_id, turn)

    if "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"audio": base64.b64encode(audio).decode(), "words": words, "mime": media_type})

    return Response(content=audio, media_type=media_type, headers={"Cache-Control": "no-store"})


@router.get("/timings/{project_id}/{task_id}/{turn}")
async def timings(project_id: str, task_id: str, turn: int) -> dict:
    """The stored word timings for one answer, so a replay can follow along."""
    settings = get_setting()

    with http_errors(f"task {task_id}"):
        return {"words": await word_timings(project_id, task_id, turn, settings)}
