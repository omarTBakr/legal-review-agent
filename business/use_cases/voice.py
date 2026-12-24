"""Speech in and out, and keeping the recordings beside the thread they belong to."""

import asyncio

from data.clients.voice.factory import get_asr, get_tts
from data.storage.audio_store import ANSWER, QUESTION, read_timings, store_audio, store_timings
from data.storage.chat_store import read_thread, save_thread
from shared.config import Settings
from shared.exceptions.voice import SynthesisError, TranscriptionError
from shared.logger import get_logger

logger = get_logger(__name__)

# a spoken question is short; this is a generous ceiling on a 16 kHz mono WAV
MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_SPOKEN_CHARACTERS = 4000


async def transcribe_question(
    data: bytes, settings: Settings, language: str = "", project_id: str = "", task_id: str = "", turn: int = -1
) -> tuple[str, str]:
    """
    The words of a recording, and the key it was kept under.

    The key is empty when the recording belongs to no turn, or is not being kept.
    """
    if not data:
        raise TranscriptionError("the recording is empty")
    if len(data) > MAX_AUDIO_BYTES:
        raise TranscriptionError(f"the recording is larger than {MAX_AUDIO_BYTES // (1024 * 1024)} MB")

    text = await get_asr().transcribe(data, language)

    key = ""
    if project_id and task_id and turn >= 0:
        key = await asyncio.to_thread(store_audio, project_id, task_id, turn, QUESTION, data, settings)

    logger.info("transcribed %d bytes into %d characters", len(data), len(text))

    return text, key


async def speak_answer(
    text: str,
    settings: Settings,
    voice: str = "",
    language: str = "",
    project_id: str = "",
    task_id: str = "",
    turn: int = -1,
) -> tuple[bytes, list[dict], str]:
    """The answer read aloud: the audio, when each word is spoken, and the media type."""
    if len(text) > MAX_SPOKEN_CHARACTERS:
        raise SynthesisError(f"at most {MAX_SPOKEN_CHARACTERS} characters can be read aloud at once")

    audio, words, media_type = await get_tts().speak_timed(text, voice or settings.tts_voice, language or settings.tts_language)

    if project_id and task_id and turn >= 0:
        await asyncio.to_thread(_remember_answer, project_id, task_id, turn, audio, words, media_type, settings)

    return audio, words, media_type


async def word_timings(project_id: str, task_id: str, turn: int, settings: Settings) -> list[dict]:
    """When each word of a stored answer is spoken, so a replay can follow along."""
    return await asyncio.to_thread(read_timings, project_id, task_id, turn, settings)


def _remember_answer(project_id: str, task_id: str, turn: int, audio: bytes, words: list, media_type: str, settings) -> None:
    """Stores the spoken answer and notes it on its turn. Runs in a thread."""
    key = store_audio(project_id, task_id, turn, ANSWER, audio, settings, media_type)
    if not key:
        return

    store_timings(project_id, task_id, turn, words, settings)

    thread = read_thread(project_id, task_id, settings)
    if turn < len(thread.turns):
        thread.turns[turn].answer_audio = key
        save_thread(thread, settings)
