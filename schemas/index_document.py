from dataclasses import dataclass


@dataclass
class IndexDocumentInput:
    """A project's document whose text is already in the bucket."""

    task_id: str
    pdf_key: str


@dataclass
class IndexDocumentOutput:
    """Whether it can be searched by meaning now."""

    indexed: bool = False
