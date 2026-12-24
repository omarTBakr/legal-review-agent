"""
NVIDIA's hosted models, over the shared OpenAI-compatible client.

`integrate.api.nvidia.com/v1` speaks the same protocol as OpenRouter, so this is
settings and an error message. There is no 402: the account is not billed per
call the way OpenRouter is, and a refusal is a 401 for a bad key or a 429 for
too many of them, both of which the base already reports.
"""

from collections.abc import Sequence

import httpx

from data.clients.llm.messages import ChatMessage, ToolSpec
from data.clients.llm.openai_compatible import OpenAICompatibleLLM
from shared.config import Settings
from shared.exceptions.llm import LLMConfigurationError
from shared.schemas.prompt import Prompt


class NvidiaLLM(OpenAICompatibleLLM):
    """LLMInterface over NVIDIA's chat-completions API."""

    vendor = "NVIDIA"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        if not settings.nvidia_api_key:
            raise LLMConfigurationError("NVIDIA_API_KEY is not set")

        super().__init__(settings, client)

    @property
    def model(self) -> str:
        return self._settings.nvidia_model

    @property
    def _base_url(self) -> str:
        return self._settings.nvidia_base_url

    @property
    def _api_key(self) -> str:
        return self._settings.nvidia_api_key

    def _payload(self, prompt: Prompt, **variables) -> dict:
        """The shared request, plus NVIDIA's own switch for reasoning models."""
        payload = super()._payload(prompt, **variables)
        payload["chat_template_kwargs"] = {"enable_thinking": self._settings.nvidia_think}

        return payload

    def _conversation(self, messages: Sequence[ChatMessage], tools: Sequence[ToolSpec]) -> dict:
        payload = super()._conversation(messages, tools)
        payload["chat_template_kwargs"] = {"enable_thinking": self._settings.nvidia_think}

        return payload
