from enum import Enum


class PromptName(Enum):
    """The prompts in business/prompts/, addressable by name."""

    LEGAL_ADVICE = "legal_advice"
    MERGE_ADVICE = "merge_advice"
    SECOND_LOOK = "second_look"
    HUMAN_FOLLOWUP = "human_followup"
    REVIEW_CHAT = "review_chat"
    PROJECT_CHAT = "project_chat"
