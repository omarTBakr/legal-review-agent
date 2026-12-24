"""
ReAct: finding a quote the model could not copy, by looking for it.

For the few that are still not in the contract after the corrections. The model
gets two tools and three steps for one quote. Everything it answers goes through
the same check, so a confident wrong answer changes nothing.
"""

import json

from business.documents.batching import iter_batch_pages
from business.prompts import get_prompt
from business.review.citations.reflect import improved
from business.search.chunking import chunk_document
from business.search.words import rank_by_words
from data.clients.llm.interface import LLMInterface
from data.clients.llm.messages import ChatMessage, ToolCall, ToolSpec
from shared.enums.PromptName import PromptName
from shared.exceptions.llm import LLMConfigurationError, LLMError
from shared.logger import get_logger
from shared.schemas.key_risk import KeyRisk

logger = get_logger(__name__)

MAX_STEPS = 3
SHOWN = 4
_PAGE_CHARACTERS = 8000

TOOLS = (
    ToolSpec(
        "search_text",
        "Find the passages of the contract that share the most words with your search.",
        {"type": "object", "properties": {"words": {"type": "string"}}, "required": ["words"]},
    ),
    ToolSpec(
        "read_page",
        "Read one page of the contract.",
        {"type": "object", "properties": {"page": {"type": "integer"}}, "required": ["page"]},
    ),
)
ANSWER_NOW = 'Reply now with the JSON object only: {"quote": "..."}. Use an empty string if the contract does not say it.'


async def look_up(llm: LLMInterface, document: str, text: str, risk: KeyRisk) -> KeyRisk | None:
    """The risk with a quote that is in the contract, or None when none was found."""
    prompt = get_prompt(PromptName.CITATION_LOOK_UP)
    messages = [
        ChatMessage("system", prompt.system),
        ChatMessage("user", prompt.render(pdf_key=document, description=risk.description, page=risk.page, quote=risk.quote)),
    ]

    try:
        for step in range(MAX_STEPS + 1):
            last = step == MAX_STEPS
            if last:
                messages.append(ChatMessage("user", ANSWER_NOW))

            words, calls = [], []
            async for piece in llm.converse(messages, () if last else TOOLS, name=prompt.name.value):
                (calls if isinstance(piece, ToolCall) else words).append(piece)

            written = "".join(words).strip()
            if last or not calls:
                quote = llm.parse_json_object(written, prompt.name.value).get("quote")
                return improved(risk, {"quote": quote}, text)

            messages.append(ChatMessage("assistant", written, tuple(calls)))
            messages += [ChatMessage("tool", run(call, text), tool_call_id=call.id, tool_name=call.name) for call in calls]
    except LLMConfigurationError:
        raise
    except LLMError as exc:
        # a model without tools ends here too: the quote stays unverified, and says so
        logger.warning("%s: could not look up a quote: %s", document, str(exc)[:200])

    return None


def run(call: ToolCall, text: str) -> str:
    """One tool's answer. A call that makes no sense is told so, and costs a step."""
    arguments = call.arguments or {}

    if call.name == "search_text" and str(arguments.get("words") or "").strip():
        chunks = chunk_document(text)
        ranked = rank_by_words([chunk.text for chunk in chunks], str(arguments["words"]))[:SHOWN]
        return "\n\n".join(f"[page {chunks[index].page}]\n{chunks[index].text}" for index in ranked) or "Nothing found."

    if call.name == "read_page":
        page = next((body for number, body in iter_batch_pages(text) if str(number) == str(arguments.get("page"))), "")
        return page[:_PAGE_CHARACTERS] or "There is no such page."

    return f"Not understood: {call.name} {json.dumps(arguments)}"
