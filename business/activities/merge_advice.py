from temporalio import activity

from business.prompts import get_prompt
from business.review.merge_risks import merged_advice, parts_for_summary
from data.clients.llm import get_llm
from shared import tracing
from shared.enums.PromptName import PromptName
from shared.exceptions.llm import LLMResponseError
from shared.schemas.merge_advice import MergeAdviceInput, MergeAdviceOutput


@activity.defn
async def merge_advice(payload: MergeAdviceInput) -> MergeAdviceOutput:
    """
    Reduces the per-batch advice for one document to a single answer.

    The risks are put together in code, so none is lost or reworded; the model
    writes the summary and decides whether an open question still matters.

    A document that fitted in one batch needs no model call, so it skips
    straight through rather than paying for a round trip that cannot change
    anything.
    """
    activity.logger.info("[task %s] merging %d part(s) for %s", payload.task_id, len(payload.parts), payload.pdf_key)

    if not payload.parts:
        raise LLMResponseError(f"nothing to merge for {payload.pdf_key}")

    if len(payload.parts) == 1:
        activity.logger.info("[task %s] %s had one batch; nothing to merge", payload.task_id, payload.pdf_key)
        return MergeAdviceOutput(advice=payload.parts[0])

    try:
        with tracing.step("merge_advice", payload.task_id, document=payload.pdf_key, parts=len(payload.parts)):
            raw = await get_llm().complete_json(
                get_prompt(PromptName.MERGE_ADVICE),
                pdf_key=payload.pdf_key,
                parts=parts_for_summary(payload.parts),
            )
        advice = merged_advice(raw, payload.parts)
    except ValueError as exc:
        activity.logger.error("[task %s] unusable merge for %s: %s", payload.task_id, payload.pdf_key, exc)
        raise LLMResponseError(f"merged advice for {payload.pdf_key} was unusable: {exc}") from exc
    except Exception:
        activity.logger.exception("[task %s] failed to merge advice for %s", payload.task_id, payload.pdf_key)
        raise

    activity.logger.info(
        "[task %s] %s merged into %d risk(s)%s",
        payload.task_id,
        payload.pdf_key,
        len(advice.key_risks),
        ", needs a human" if advice.needs_human else "",
    )

    return MergeAdviceOutput(advice=advice)
