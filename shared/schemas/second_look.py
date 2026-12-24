from dataclasses import dataclass

from shared.schemas.legal_advice import LegalAdvice


@dataclass
class SecondLookInput:
    """The advice of the first reading, and where the document's text is."""

    task_id: str
    pdf_key: str
    advice: LegalAdvice
    md_key: str
    md_bucket: str = ""


@dataclass
class SecondLookOutput:
    advice: LegalAdvice
