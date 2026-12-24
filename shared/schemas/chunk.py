from dataclasses import dataclass


@dataclass(frozen=True)
class Chunk:
    """One searchable piece of a document."""

    index: int
    page: int
    heading: str
    text: str
    # where the text sits on its page, so the evaluation can compare positions
    start: int = 0
    end: int = 0

    @property
    def for_embedding(self) -> str:
        """The text with its heading in front, when the heading is not already in it."""
        if not self.heading or self.heading in self.text:
            return self.text

        return f"{self.heading}\n{self.text}"
