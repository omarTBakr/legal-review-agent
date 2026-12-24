import asyncio

from temporalio import activity

from business.review.reading import look_again, with_missing_facts, with_second_look
from data.clients.llm import get_llm
from data.storage.advice_store import read_markdown
from shared import tracing
from shared.config import get_setting
from shared.schemas.second_look import SecondLookInput, SecondLookOutput


@activity.defn
async def second_look(payload: SecondLookInput) -> SecondLookOutput:
    """Reads the clauses nothing was reported from once more, and checks for missing facts."""
    settings = get_setting()
    markdown = await asyncio.to_thread(read_markdown, payload.pdf_key, settings, payload.md_bucket)
    advice = with_missing_facts(payload.advice, markdown)

    if not settings.legal_second_look:
        return SecondLookOutput(advice=advice)

    with tracing.step("second_look", payload.task_id, document=payload.pdf_key):
        look = await look_again(get_llm(), payload.pdf_key, markdown, advice.key_risks)

    activity.logger.info(
        "[task %s] %s: second look at %d excerpt(s) added %d risk(s), %d failed",
        payload.task_id,
        payload.pdf_key,
        look.excerpts,
        len(look.risks),
        look.failed,
    )

    return SecondLookOutput(advice=with_second_look(advice, look))
