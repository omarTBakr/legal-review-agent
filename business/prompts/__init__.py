"""Prompt text, one file per prompt, addressable by PromptName.

    from business.prompts import get_prompt
    from shared.enums.PromptName import PromptName

    prompt = get_prompt(PromptName.LEGAL_ADVICE)

Keeping the text here rather than inline in the activities means it can be read
and edited without touching the code that sends it.

A prompt that changes gets a new file and a higher version. The old ones stay, so
an old result can be reproduced and two versions can be compared on the same
contracts: get_prompt(PromptName.LEGAL_ADVICE, version=1).
"""

from business.prompts.citation_look_up import PROMPT as CITATION_LOOK_UP_PROMPT
from business.prompts.citation_reflect import PROMPT as CITATION_REFLECT_V1
from business.prompts.citation_reflect_v2 import PROMPT as CITATION_REFLECT_V2
from business.prompts.human_followup import PROMPT as HUMAN_FOLLOWUP_PROMPT
from business.prompts.legal_advice_v1 import PROMPT as LEGAL_ADVICE_V1
from business.prompts.legal_advice_v2 import PROMPT as LEGAL_ADVICE_V2
from business.prompts.legal_advice_v3 import PROMPT as LEGAL_ADVICE_V3
from business.prompts.legal_advice_v4 import PROMPT as LEGAL_ADVICE_V4
from business.prompts.legal_advice_v5 import PROMPT as LEGAL_ADVICE_V5
from business.prompts.legal_advice_v6 import PROMPT as LEGAL_ADVICE_V6
from business.prompts.legal_advice_v7 import PROMPT as LEGAL_ADVICE_V7
from business.prompts.legal_advice_v8 import PROMPT as LEGAL_ADVICE_V8
from business.prompts.merge_advice_v1 import PROMPT as MERGE_ADVICE_V1
from business.prompts.merge_advice_v2 import PROMPT as MERGE_ADVICE_V2
from business.prompts.project_chat import PROMPT as PROJECT_CHAT_PROMPT
from business.prompts.review_chat import PROMPT as REVIEW_CHAT_PROMPT
from business.prompts.second_look import PROMPT as SECOND_LOOK_V1
from business.prompts.second_look_v2 import PROMPT as SECOND_LOOK_V2
from business.prompts.second_look_v3 import PROMPT as SECOND_LOOK_V3
from business.prompts.second_look_v4 import PROMPT as SECOND_LOOK_V4
from business.prompts.second_look_v5 import PROMPT as SECOND_LOOK_V5
from business.prompts.second_look_v6 import PROMPT as SECOND_LOOK_V6
from shared.enums.PromptName import PromptName
from shared.schemas.prompt import Prompt

# oldest first; the last one is what the product uses
_PROMPTS = {
    PromptName.LEGAL_ADVICE: (
        LEGAL_ADVICE_V1,
        LEGAL_ADVICE_V2,
        LEGAL_ADVICE_V3,
        LEGAL_ADVICE_V4,
        LEGAL_ADVICE_V5,
        LEGAL_ADVICE_V6,
        LEGAL_ADVICE_V7,
        LEGAL_ADVICE_V8,
    ),
    PromptName.MERGE_ADVICE: (MERGE_ADVICE_V1, MERGE_ADVICE_V2),
    PromptName.HUMAN_FOLLOWUP: (HUMAN_FOLLOWUP_PROMPT,),
    PromptName.REVIEW_CHAT: (REVIEW_CHAT_PROMPT,),
    PromptName.SECOND_LOOK: (SECOND_LOOK_V1, SECOND_LOOK_V2, SECOND_LOOK_V3, SECOND_LOOK_V4, SECOND_LOOK_V5, SECOND_LOOK_V6),
    PromptName.CITATION_REFLECT: (CITATION_REFLECT_V1, CITATION_REFLECT_V2),
    PromptName.CITATION_LOOK_UP: (CITATION_LOOK_UP_PROMPT,),
    PromptName.PROJECT_CHAT: (PROJECT_CHAT_PROMPT,),
}


def prompt_versions(name: PromptName) -> tuple[Prompt, ...]:
    """Every version of a prompt, oldest first."""
    try:
        return _PROMPTS[name]
    except KeyError as exc:
        raise KeyError(f"no prompt registered for {name}") from exc


def get_prompt(name: PromptName, version: int = 0) -> Prompt:
    """The prompt registered under `name`: its newest version, or the one asked for."""
    versions = prompt_versions(name)
    if not version:
        return versions[-1]

    for prompt in versions:
        if prompt.version == version:
            return prompt

    raise KeyError(f"{name.value} has no version {version}, only {', '.join(str(p.version) for p in versions)}")


__all__ = ["Prompt", "get_prompt", "prompt_versions"]
