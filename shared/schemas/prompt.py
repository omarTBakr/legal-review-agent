from dataclasses import dataclass, field

from shared.enums.PromptName import PromptName


@dataclass(frozen=True)
class Prompt:
    """
    A named system/user pair.

    Frozen so a prompt cannot be mutated by whoever renders it, and templated
    with str.format so the text stays readable as text.
    """

    name: PromptName
    system: str
    user_template: str
    # most replies here are parsed as JSON; a prompt that wants prose says so,
    # and the client stops demanding a JSON object for it
    expects_json: bool = True
    # the JSON Schema a reply has to follow, for providers that enforce one
    schema: dict | None = field(default=None, compare=False)
    # quotes are asked for as sentence numbers: see business/review/sentences.py
    cites_by_number: bool = False
    # raised by adding a file, never by editing one: see docs/prompts.md
    version: int = 1

    @property
    def label(self) -> str:
        """How a trace or a saved result names it: "legal_advice v2"."""
        return f"{self.name.value} v{self.version}"

    def render(self, **variables) -> str:
        """
        Fills the template.

        Raises KeyError naming the missing variable rather than sending a
        half-filled prompt to a paid API.
        """
        try:
            return self.user_template.format(**variables)
        except KeyError as exc:
            raise KeyError(f"prompt {self.name.value} is missing variable {exc}") from exc
