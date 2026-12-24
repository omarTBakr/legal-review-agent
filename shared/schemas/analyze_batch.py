from dataclasses import dataclass

from shared.schemas.legal_advice import LegalAdvice
from shared.schemas.page_batch import PageBatch


@dataclass
class AnalyzeBatchInput:
    """One batch of pages to send to the model."""

    task_id: str
    pdf_key: str
    batch: PageBatch
    batch_count: int
    # where the document's text is; the batch holds its own when this is empty
    md_key: str = ""
    md_bucket: str = ""


@dataclass
class AnalyzeBatchOutput:
    advice: LegalAdvice
