"""
The loop: the model asks for tools until it can answer, or until it has had its turns.

The limits are here and not in the prompt, because a prompt is a request. The
model cannot take a fifth step, repeat a lookup, or run more than a few at once.
"""

import json
import re
from collections import Counter
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from business.chat.library import Library
from business.chat.tools import DOING, SPECS, Toolbox
from business.prompts import get_prompt
from business.search.pages import terms
from data.clients.llm.interface import LLMInterface
from data.clients.llm.messages import ChatMessage, ToolCall
from shared import tracing
from shared.enums.PromptName import PromptName
from shared.exceptions.llm import LLMResponseError
from shared.logger import get_logger
from shared.schemas.chat import ChatTurn

logger = get_logger(__name__)

MAX_STEPS = 4
MAX_CALLS_PER_STEP = 5
HISTORY_TURNS = 6
MAX_LISTED = 40
# about 15,000 tokens of findings: past this a small context window would silently drop the question
MAX_FOUND_CHARACTERS = 60000

# Sent as a message, with the tools taken away. Told only that it may not call
# tools, the 120B reviewer model returned an empty answer every time.
ANSWER_NOW = "Answer my question now from what you have found. If something is missing, say what."

# Seen in the first trial: asked about something unusual, the model wrote that
# it had searched every contract, and had searched none.
LOOK_FIRST = (
    "You have not looked anything up yet, so you cannot say what the contracts contain or that you searched them. "
    "Call the tools you need now. Only if my message needs nothing from the contracts, reply to it directly."
)

_SENTENCE = re.compile(r"(?<=[.;!?])\s+(?=[A-Z“\"(])")
_PAGES = re.compile(r"\b(?:pp?\.|pages?)\s*(\d+(?:\s*(?:[-–,&]|and|to)\s*(?:pp?\.\s*)?\d+)*)", re.IGNORECASE)


@dataclass
class Answer:
    """An answer as it takes shape."""

    text: str = ""
    steps: list[str] = field(default_factory=list)
    pages: list[tuple[str, int]] = field(default_factory=list)

    def citations(self, library: Library) -> list[str]:
        """
        The pages the answer names, out of those that were read.

        An answer that names none cites none: listing whatever was looked at
        would read as evidence it never claimed.
        """
        seen = list(dict.fromkeys(self.pages))
        names = {key: library.name_of(key) for key, _ in seen}
        chosen: set[tuple[str, int]] = set()
        about = set(names)

        # "p. 3" of which contract? the one its sentence is about, or the last
        # one mentioned before it
        for sentence in _SENTENCE.split(self.text):
            about = documents_named(sentence, names) or about
            numbers = pages_named(sentence)
            cited = {page for page in seen if page[1] in numbers}
            chosen |= {page for page in cited if page[0] in about} or cited

        return [f"{key} p. {number}" for key, number in sorted(chosen)]

    def unread_pages(self) -> list[int]:
        """Page numbers the answer cites that no tool ever returned: a citation to check by hand."""
        read = {number for _, number in self.pages}

        return sorted(pages_named(self.text) - read)


def pages_named(text: str) -> set[int]:
    """Every page number written as "p. 7", "pages 3-5" or "pp. 2 and 9"."""
    named: set[int] = set()

    for match in _PAGES.finditer(text):
        for start, end in re.findall(r"(\d+)(?:\s*(?:[-–]|to)\s*(\d+))?", match.group(1)):
            last = int(end) if end else int(start)
            # "pages 3-5" is three pages; a wild range is just its two ends
            named |= set(range(int(start), last + 1)) if 0 <= last - int(start) <= 20 else {int(start), last}

    return named


def documents_named(sentence: str, names: dict[str, str]) -> set[str]:
    """
    Which documents a sentence is about, by the words only their names have.

    "The distributor agreement renews" means `acme-distributor-agreement.pdf`:
    "distributor" is in no other name, and "agreement" is in all of them.
    """
    words = {key: set(terms(name.removesuffix(".pdf").replace("-", " ").replace("_", " "))) for key, name in names.items()}
    said = set(terms(sentence))
    counts = Counter(word for found in words.values() for word in found)

    return {key for key, found in words.items() if any(counts[word] == 1 and word in said for word in found if len(word) > 2)}


def describe(library: Library) -> str:
    """What the model is told it can look at: every document, and a summary of those being asked about."""
    lines = []
    focus = [document for document in library.documents if document.in_focus]

    for document, advice in library.advice_of(focus):
        lines.append(f"- {document.name} (the review being asked about)")
        if advice is not None:
            lines.append(f"  Summary: {advice.summary}")

    others = [document for document in library.documents if not document.in_focus]
    lines += [f"- {document.name}" for document in others[:MAX_LISTED]]
    if len(others) > MAX_LISTED:
        lines.append(f"- and {len(others) - MAX_LISTED} more, which a search also covers")

    return "\n".join(lines)


def opening(library: Library, history: list[ChatTurn], question: str) -> list[ChatMessage]:
    """The conversation as it stands when a question arrives."""
    prompt = get_prompt(PromptName.PROJECT_CHAT)
    messages = [ChatMessage("system", prompt.system)]

    for turn in history[-HISTORY_TURNS:]:
        messages += [ChatMessage("user", turn.question), ChatMessage("assistant", turn.answer)]

    return [*messages, ChatMessage("user", prompt.render(documents=describe(library), question=question))]


async def answer_with_tools(
    llm: LLMInterface, toolbox: Toolbox, messages: list[ChatMessage], answer: Answer, task_id: str
) -> AsyncIterator[tuple[str, str]]:
    """
    Fills in `answer`, yielding what happens on the way: ("status", what is about
    to be done), ("step", what was done) and ("delta", text).

    Text written before a tool call is thinking aloud, not the answer: a "status"
    event means that what was shown so far should be cleared.
    """
    done: set[str] = set()
    steps = found = 0
    reminded = False

    while True:
        finishing = steps >= MAX_STEPS or found >= MAX_FOUND_CHARACTERS
        if finishing:
            messages.append(ChatMessage("user", ANSWER_NOW))

        text, calls = [], []
        async for piece in llm.converse(messages, () if finishing else SPECS, name=PromptName.PROJECT_CHAT.value):
            if isinstance(piece, ToolCall):
                calls.append(piece)
            else:
                text.append(piece)
                yield "delta", piece

        written = "".join(text).strip()
        if finishing or not calls:
            if not finishing and not answer.steps and not reminded:
                reminded = True
                yield "status", "Looking it up in the contracts…"
                messages += [ChatMessage("assistant", written or "…"), ChatMessage("user", LOOK_FIRST)]
                continue
            if written:
                answer.text = written
                return
            if finishing:
                raise LLMResponseError("the model finished without writing an answer")
            # neither a tool nor a word: ask for the answer outright
            steps = MAX_STEPS
            continue

        steps += 1
        messages.append(ChatMessage("assistant", written, tuple(calls)))

        for position, call in enumerate(calls):
            key = f"{call.name} {json.dumps(call.arguments, sort_keys=True)}"
            # every call needs a reply, even a refused one, or the next request is invalid
            if position >= MAX_CALLS_PER_STEP:
                reply = f"Not run: at most {MAX_CALLS_PER_STEP} at once."
            elif key in done:
                reply = "You already have this result, above."
            else:
                done.add(key)
                yield "status", DOING.get(call.name, "Looking it up…")
                with tracing.step(f"tool: {call.name}", task_id, own_trace=True):
                    result = await toolbox.run(call)
                reply = result.text
                found += len(reply)
                answer.pages += result.pages
                answer.steps.append(result.label)
                yield "step", result.label

            messages.append(ChatMessage("tool", reply, tool_call_id=call.id, tool_name=call.name))

        logger.info("[task %s] chat step %d: %s", task_id, steps, ", ".join(call.name for call in calls))
