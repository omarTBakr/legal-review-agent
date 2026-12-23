"""An LLM that reports every call to Langfuse and is otherwise the one it wraps."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime

from interfaces.llm.interface import LLMInterface
from prompts.prompt import Prompt
from utils import tracing


class TracedLLM(LLMInterface):
    """
    Wraps any implementation, so no provider has to know about tracing.

    `complete_json` is inherited and goes through `complete`, so a reply that is
    then rejected as unusable JSON is still in the trace.
    """

    def __init__(self, inner: LLMInterface):
        self._inner = inner

    @property
    def model(self) -> str:
        return getattr(self._inner, "model", type(self._inner).__name__)

    def _start(self, prompt: Prompt, variables: dict):
        return tracing.client().start_observation(
            name=prompt.name.value,
            as_type="generation",
            model=self.model,
            input=[
                {"role": "system", "content": tracing.shown(prompt.system)},
                {"role": "user", "content": tracing.shown(prompt.render(**variables))},
            ],
        )

    async def complete(self, prompt: Prompt, **variables) -> str:
        generation, usage = self._start(prompt, variables), tracing.start_usage()

        try:
            reply = await self._inner.complete(prompt, **variables)
        except Exception as exc:
            # the message can quote the reply, so only its kind is certain to be safe
            generation.update(level="ERROR", status_message=type(exc).__name__, usage_details=usage or None)
            raise
        else:
            generation.update(output=tracing.shown(reply), usage_details=usage or None)
            return reply
        finally:
            generation.end()

    async def stream(self, prompt: Prompt, **variables) -> AsyncIterator[str]:
        generation, usage = self._start(prompt, variables), tracing.start_usage()
        written: list[str] = []

        try:
            async for chunk in self._inner.stream(prompt, **variables):
                if not written:
                    # what Langfuse calls the time to the first token
                    generation.update(completion_start_time=datetime.now(UTC))
                written.append(chunk)
                yield chunk
        except Exception as exc:
            generation.update(level="ERROR", status_message=type(exc).__name__)
            raise
        finally:
            # also reached when the reader closes the page halfway
            generation.update(output=tracing.shown("".join(written)), usage_details=usage or None)
            generation.end()

    async def aclose(self) -> None:
        close = getattr(self._inner, "aclose", None)
        if close is not None:
            await close()
