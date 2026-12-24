import asyncio
from dataclasses import replace

from temporalio import activity

from business.documents.batching import pages_between
from business.prompts import get_prompt
from business.review.citations import cite_well
from business.review.definitions import definitions_for
from business.review.sentences import ask_for_risks
from data.clients.llm import get_llm
from data.storage.advice_store import read_markdown
from shared import tracing
from shared.config import get_setting
from shared.enums.PromptName import PromptName
from shared.exceptions.llm import LLMResponseError
from shared.schemas.analyze_batch import AnalyzeBatchInput, AnalyzeBatchOutput
from shared.schemas.legal_advice import LegalAdvice
from shared.schemas.page_batch import PageBatch


@activity.defn
async def analyze_batch(payload: AnalyzeBatchInput) -> AnalyzeBatchOutput:
    """Sends one batch of pages to the model and validates what comes back."""
    batch, document = await _with_text(payload)

    activity.logger.info(
        "[task %s] analysing %s %s (%d of %d)",
        payload.task_id,
        payload.pdf_key,
        batch.label,
        batch.index + 1,
        payload.batch_count,
    )

    prompt = get_prompt(PromptName.LEGAL_ADVICE, get_setting().legal_prompt_version)

    try:
        with tracing.step("analyze_batch", payload.task_id, document=payload.pdf_key, pages=batch.label, prompt=prompt.label):
            raw = await ask_for_risks(
                get_llm(),
                prompt,
                batch.markdown,
                pdf_key=payload.pdf_key,
                batch_label=batch.label,
                batch_number=batch.index + 1,
                batch_count=payload.batch_count,
                definitions=definitions_for(batch.markdown, document) or "none",
            )
    except Exception:
        activity.logger.exception("[task %s] the model failed on %s %s", payload.task_id, payload.pdf_key, batch.label)
        raise

    # the model is not trusted past this point
    try:
        advice = LegalAdvice.from_model(raw)
    except ValueError as exc:
        activity.logger.error("[task %s] unusable advice for %s: %s", payload.task_id, payload.pdf_key, exc)
        raise LLMResponseError(f"advice for {payload.pdf_key} {batch.label} was unusable: {exc}") from exc

    # nor is anything it says about where a risk came from
    with tracing.step("citations", payload.task_id, document=payload.pdf_key, pages=batch.label):
        advice.key_risks, _ = await cite_well(get_llm(), payload.pdf_key, batch.markdown, advice.key_risks)
    unverified = sum(not risk.quote_verified for risk in advice.key_risks)

    if advice.key_risks:
        verified = 1 - unverified / len(advice.key_risks)
        tracing.score(payload.task_id, "quotes_verified", verified, comment=f"{payload.pdf_key} {batch.label}")

    if unverified:
        activity.logger.warning(
            "[task %s] %s %s: %d quote(s) not found in the excerpt",
            payload.task_id,
            payload.pdf_key,
            batch.label,
            unverified,
        )

    activity.logger.info(
        "[task %s] %s %s: %d risk(s), %d unverified%s",
        payload.task_id,
        payload.pdf_key,
        batch.label,
        len(advice.key_risks),
        unverified,
        ", needs a human" if advice.needs_human else "",
    )

    return AnalyzeBatchOutput(advice=advice)


async def _with_text(payload: AnalyzeBatchInput) -> tuple[PageBatch, str]:
    """
    The batch with its text, and the whole document it is part of.

    A review that started before the text stayed in the bucket carries it in the
    batch. Such a batch is all there is to see of the document.
    """
    if not payload.md_key:
        return payload.batch, payload.batch.markdown

    document = await asyncio.to_thread(read_markdown, payload.pdf_key, get_setting(), payload.md_bucket)
    text = pages_between(document, payload.batch.first_page, payload.batch.last_page)

    return replace(payload.batch, markdown=text), document
