import hashlib

import pytest

from business.prompts import get_prompt, prompt_versions
from shared.enums.PromptName import PromptName
from shared.schemas.prompt import Prompt

ADVICE_VARS = {
    "pdf_key": "contract.pdf",
    "batch_label": "pages 1-2",
    "batch_number": 1,
    "batch_count": 3,
    "definitions": "none",
    "markdown": "Clause 1.",
}


@pytest.mark.parametrize("name", list(PromptName))
def test_every_name_resolves(name):
    assert isinstance(get_prompt(name), Prompt)


@pytest.mark.parametrize("name", list(PromptName))
def test_the_prompt_knows_its_own_name(name):
    assert get_prompt(name).name is name


@pytest.mark.parametrize("name", list(PromptName))
def test_every_prompt_has_a_system_and_a_template(name):
    prompt = get_prompt(name)

    assert prompt.system.strip()
    assert prompt.user_template.strip()


@pytest.mark.parametrize("name", [name for name in PromptName if get_prompt(name).expects_json])
def test_a_prompt_parsed_as_json_asks_for_json(name):
    """Those replies go through from_model, so they have to be JSON."""
    assert "json" in get_prompt(name).system.lower()


def test_the_chat_prompt_wants_prose():
    """Its answer is read aloud, so a JSON object would be absurd."""
    prompt = get_prompt(PromptName.REVIEW_CHAT)

    assert prompt.expects_json is False
    assert "no json" in prompt.system.lower()


def test_rendering_fills_the_template():
    rendered = get_prompt(PromptName.LEGAL_ADVICE).render(**ADVICE_VARS)

    assert "contract.pdf" in rendered
    assert "pages 1-2" in rendered
    assert "Clause 1." in rendered


def test_a_missing_variable_names_itself():
    """Better than sending a half-filled prompt to a paid API."""
    with pytest.raises(KeyError, match="batch_label"):
        get_prompt(PromptName.LEGAL_ADVICE).render(pdf_key="a.pdf")


def test_prompts_are_frozen():
    from dataclasses import FrozenInstanceError

    with pytest.raises(FrozenInstanceError):
        get_prompt(PromptName.LEGAL_ADVICE).system = "something else"


def test_the_followup_prompt_tells_the_model_to_stop_asking():
    """Otherwise a document could bounce between the model and a human forever."""
    system = get_prompt(PromptName.HUMAN_FOLLOWUP).system.lower()

    assert "needs_human" in system and "false" in system


def test_an_unregistered_name_raises():
    with pytest.raises(KeyError):
        get_prompt("legal_advice")


# --- versions ------------------------------------------------------------

# the text of every version that has been measured or shipped
LOCKED = {
    "second_look v6": "04ec2cfa723c6e44",
    "legal_advice v8": "25201a610d737864",
    "legal_advice v7": "afcf82fd255a83aa",
    "second_look v5": "a1ddace65a1331ca",
    "citation_reflect v2": "b5eaa22fae932ea1",
    "second_look v4": "ef991a14381a3c0f",
    "legal_advice v6": "02cc0626766b8493",
    "second_look v3": "4e5a153684390ea8",
    "legal_advice v5": "08f94d8171a2911b",
    "citation_look_up v1": "2d58d4b244923e14",
    "citation_reflect v1": "4eadbc13b4c1497a",
    "second_look v2": "33d16b8c898b0e02",
    "legal_advice v4": "a9cf3be195dd53fa",
    "legal_advice v1": "b0e71ef4b623ec06",
    "legal_advice v2": "bea608ee66f5a39d",
    "legal_advice v3": "6d6b487f9a85b1b0",
    "second_look v1": "4c5f52d99b9c7b45",
    "merge_advice v1": "f60020233510da21",
    "merge_advice v2": "fd3b23ad5a81cd5a",
    "human_followup v1": "d09de29f998ec371",
    "review_chat v1": "e80fca82486ed036",
    "project_chat v1": "b0e0d83622eb3bb7",
}


@pytest.mark.parametrize("name", list(PromptName))
def test_a_version_never_changes_once_it_exists(name):
    """Results are saved under a version. To change a prompt, add a file and a line here."""
    for prompt in prompt_versions(name):
        text = hashlib.sha256((prompt.system + prompt.user_template).encode()).hexdigest()[:16]
        assert LOCKED.get(prompt.label) == text, f"{prompt.label} was edited: add a new version instead"


@pytest.mark.parametrize("name", list(PromptName))
def test_versions_count_up_and_the_newest_is_the_default(name):
    versions = prompt_versions(name)

    assert [prompt.version for prompt in versions] == list(range(1, len(versions) + 1))
    assert get_prompt(name) is versions[-1]
    assert get_prompt(name, 1) is versions[0]


def test_an_unknown_version_is_refused():
    with pytest.raises(KeyError, match="no version 99"):
        get_prompt(PromptName.LEGAL_ADVICE, 99)
