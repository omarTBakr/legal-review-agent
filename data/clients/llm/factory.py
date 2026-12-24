from data.clients.llm.interface import LLMInterface
from data.clients.llm.nvidia import NvidiaLLM
from data.clients.llm.ollama import OllamaLLM
from data.clients.llm.openrouter import OpenRouterLLM
from data.clients.llm.traced import TracedLLM
from shared import tracing
from shared.config import Settings, get_setting
from shared.enums.LLMProvider import LLMProvider
from shared.exceptions.llm import LLMConfigurationError

_instances: dict[LLMProvider, LLMInterface] = {}


def build_llm(provider: LLMProvider, settings: Settings) -> LLMInterface:
    """Constructs a fresh implementation for a provider."""
    if provider is LLMProvider.OPENROUTER:
        return OpenRouterLLM(settings)

    if provider is LLMProvider.OLLAMA:
        return OllamaLLM(settings)

    if provider is LLMProvider.NVIDIA:
        return NvidiaLLM(settings)

    # a provider added to the enum and not here should fail loudly rather than
    # silently returning the wrong client
    raise LLMConfigurationError(f"no implementation registered for provider {provider.value}")


def get_llm(provider: LLMProvider | str | None = None) -> LLMInterface:
    """
    Returns the LLM to use, cached per provider.

    With no argument it reads LLM_PROVIDER, so activities ask for "the model"
    and never name a vendor.
    """
    settings = get_setting()

    if provider is None:
        provider = settings.llm_provider
    if isinstance(provider, str):
        try:
            provider = LLMProvider.parse(provider)
        except ValueError as exc:
            raise LLMConfigurationError(str(exc)) from exc

    if provider not in _instances:
        llm = build_llm(provider, settings)
        _instances[provider] = TracedLLM(llm) if tracing.enabled() else llm

    return _instances[provider]


def set_llm(provider: LLMProvider, instance: LLMInterface) -> None:
    """Installs an implementation, for tests and for local fakes."""
    _instances[provider] = instance


def reset_llm_cache() -> None:
    _instances.clear()
