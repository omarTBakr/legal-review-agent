"""
The five things a chat answer may look up. All of them only read.

Each returns text for the model, one line for the person watching, and the pages
the text came from, so an answer's citations can be checked against what was
really read rather than taken from the model's word.
"""

import asyncio
from dataclasses import dataclass, field

from business import playbook
from business.chat.library import Document, Library
from business.documents.batching import iter_batch_pages
from business.review.compare import UNCHANGED, compare_advice, pair_documents
from business.search.project import find_clauses
from data.clients.llm.messages import ToolCall, ToolSpec
from shared.config import Settings
from shared.enums.RiskSeverity import RiskSeverity
from shared.exceptions.base import AIAgentError
from shared.exceptions.validation import ValidationError
from shared.logger import get_logger
from shared.risk_groups import GROUPS

logger = get_logger(__name__)

MAX_PAGE_CHARACTERS = 6000
MAX_ROWS = 40
MAX_QUOTE = 240


@dataclass
class ToolResult:
    """What a tool found."""

    text: str
    # one line for the person waiting, in plain words
    label: str
    pages: list[tuple[str, int]] = field(default_factory=list)


def _schema(required: tuple[str, ...] = (), **properties) -> dict:
    return {"type": "object", "properties": properties, "required": list(required)}


_DOCUMENT = {"type": "string", "description": "A document's name from the list. Leave it out to cover every document."}

SPECS = (
    ToolSpec(
        "search_contracts",
        "Finds the clauses that bear on something, by meaning and by words, in every contract of the project or in one. "
        "Use it for what a contract says. Search once per subject.",
        _schema(
            ("query",),
            query={"type": "string", "description": "What to look for, as a short phrase: 'ending the contract early'"},
            document=_DOCUMENT,
        ),
    ),
    ToolSpec(
        "read_page",
        "Reads one whole page of one document, for the words around a clause that a search found.",
        _schema(("document", "page"), document={**_DOCUMENT, "description": "The document's name"}, page={"type": "integer"}),
    ),
    ToolSpec(
        "list_risks",
        "Lists the risks the review already found, worst first. "
        "Use it for questions about risks, priorities or what to negotiate.",
        _schema(
            document=_DOCUMENT,
            topic={"type": "string", "enum": list(GROUPS)},
            minimum_severity={"type": "string", "enum": [severity.value for severity in RiskSeverity]},
        ),
    ),
    ToolSpec(
        "look_up_playbook",
        "Our example position on a kind of clause: what to ask for, what to accept, what to refuse. "
        "Use it when asked whether a term is normal or what to propose instead.",
        _schema(("topic",), topic={"type": "string", "description": "The kind of clause: 'automatic renewal'"}),
    ),
    ToolSpec(
        "compare_rounds",
        "What changed between this review and the previous or next round of the same contract.",
        _schema(),
    ),
)


# shown while a tool runs
DOING = {
    "search_contracts": "Searching the contracts… (a contract's first search takes up to a minute)",
    "read_page": "Reading a page…",
    "list_risks": "Going through the risks…",
    "look_up_playbook": "Checking the playbook…",
    "compare_rounds": "Comparing the two rounds…",
}


class Toolbox:
    """The tools, bound to one project's documents."""

    def __init__(self, library: Library, settings: Settings) -> None:
        self._library = library
        self._settings = settings
        self._tools = {
            "search_contracts": self._search,
            "read_page": self._read_page,
            "list_risks": self._list_risks,
            "look_up_playbook": self._playbook,
            "compare_rounds": self._compare,
        }

    async def run(self, call: ToolCall) -> ToolResult:
        """
        Runs one call. A mistake in it is an answer the model can act on, not a failure.

        Only the arguments a tool declares are passed on: the project is fixed
        when the toolbox is made and nothing the model writes can change it.
        """
        tool = self._tools.get(call.name)
        if tool is None:
            return ToolResult(f"There is no tool called {call.name}.", "Tried a tool that does not exist")
        if call.arguments is None:
            return ToolResult("The arguments were not a JSON object. Call the tool again.", "Repeating a garbled request")

        spec = next(spec for spec in SPECS if spec.name == call.name)
        allowed = {key: value for key, value in call.arguments.items() if key in spec.parameters["properties"]}

        try:
            return await asyncio.to_thread(tool, **allowed)
        except (AIAgentError, ValueError, TypeError) as exc:
            logger.info("tool %s refused %s: %s", call.name, sorted(allowed), exc)
            return ToolResult(f"That did not work: {exc}", f"Could not {call.name.replace('_', ' ')}")

    # --- what a contract says ---------------------------------------------

    def _search(self, query: str = "", document: str = "") -> ToolResult:
        query = str(query).strip()
        if not query:
            raise ValidationError("a search needs a query")

        documents = self._library.find(str(document or ""))
        clauses = find_clauses(
            self._library.project_id,
            query,
            [item.pdf_key for item in documents],
            self._library.text,
            self._settings.chat_context_characters,
        )
        where = documents[0].name if len(documents) == 1 else f"{len(documents)} documents"
        if not clauses:
            return ToolResult(f"Nothing in {where} matches {query!r}.", f"Searched {where} for “{query}”: nothing found")

        blocks = [
            f"[{self._library.name_of(clause.pdf_key)}, p. {clause.page}{', ' + clause.heading if clause.heading else ''}]\n"
            f"{clause.text}"
            for clause in clauses
        ]
        return ToolResult(
            "\n\n".join(blocks),
            f"Searched {where} for “{query}”: {len(clauses)} {'clause' if len(clauses) == 1 else 'clauses'}",
            [(clause.pdf_key, clause.page) for clause in clauses],
        )

    def _read_page(self, document: str = "", page: int = 0) -> ToolResult:
        if not str(document).strip() and len(self._library.documents) > 1:
            raise ValidationError("say which document to read")

        found = self._library.find(str(document or ""))[0]
        pages = dict(iter_batch_pages(self._library.text(found.pdf_key) or ""))
        if not pages:
            raise ValidationError(f"the text of {found.name} is not stored")
        if int(page) not in pages:
            raise ValidationError(f"{found.name} has pages {min(pages)} to {max(pages)}")

        text = pages[int(page)].strip()
        if len(text) > MAX_PAGE_CHARACTERS:
            text = text[:MAX_PAGE_CHARACTERS] + "\n[the page goes on]"

        return ToolResult(
            f"[{found.name}, p. {int(page)}]\n{text}", f"Read {found.name}, page {int(page)}", [(found.pdf_key, int(page))]
        )

    # --- what the review found --------------------------------------------

    def _list_risks(self, document: str = "", topic: str = "", minimum_severity: str = "") -> ToolResult:
        documents = self._library.find(str(document or ""))
        floor = RiskSeverity.parse(minimum_severity) if minimum_severity else None
        if topic and topic not in GROUPS:
            raise ValidationError(f"topic is one of: {', '.join(GROUPS)}")

        rows, unread = [], []
        for item, advice in self._library.advice_of(documents):
            if advice is None:
                unread.append(item.name)
                continue
            rows += [
                (item, risk)
                for risk in advice.key_risks
                if (not topic or risk.group == topic) and (floor is None or risk.severity >= floor)
            ]
        rows.sort(key=lambda row: row[1].severity.rank, reverse=True)

        lines = [self._risk_line(item, risk) for item, risk in rows[:MAX_ROWS]]
        if len(rows) > MAX_ROWS:
            lines.append(f"({len(rows) - MAX_ROWS} more, less serious; narrow it by topic or document to see them)")
        if unread:
            lines.append(f"Not reviewed yet: {', '.join(unread)}")

        kind = " ".join(word for word in (minimum_severity and f"{minimum_severity}+", topic and f"“{topic}”") if word)
        return ToolResult(
            "\n".join(lines) or "The review lists no such risk.",
            f"Listed the {kind + ' ' if kind else ''}risks: {len(rows)}",
            [(item.pdf_key, risk.page) for item, risk in rows[:MAX_ROWS] if risk.page],
        )

    @staticmethod
    def _risk_line(item: Document, risk) -> str:
        quote = risk.quote if len(risk.quote) <= MAX_QUOTE else risk.quote[:MAX_QUOTE] + "…"
        where = f"{item.name}" + (f", p. {risk.page}" if risk.page else "")
        doubt = "" if risk.quote_verified else " (this quote was NOT found in the document)"

        return f'- [{risk.severity.value}] {risk.description} [{where}] "{quote}"{doubt} Suggested: {risk.recommended_action}'

    def _compare(self) -> ToolResult:
        focus = self._library.reviews[self._library.focus]
        newer = next((review for review in self._library.reviews.values() if review.supersedes == focus.task_id), None)
        older = self._library.reviews.get(focus.supersedes)
        base, against = (older, focus) if older else (focus, newer)
        if against is None:
            return ToolResult(
                "There is only one round of this contract, so nothing to compare.", "Looked for another round: none"
            )

        lines, pages, moved = [], [], 0
        for base_key, against_key in pair_documents(base.pdf_keys, against.pdf_keys):
            before, after = self._library.advice(base_key), self._library.advice(against_key)
            if before is None or after is None:
                lines.append(f"{self._library.name_of(against_key)}: one of the two rounds is not reviewed yet")
                continue

            comparison = compare_advice(against_key, before, after, base_key)
            changes = [change for change in comparison.changes if change.verdict != UNCHANGED]
            moved += len(changes)
            counts = ", ".join(f"{count} {verdict}" for verdict, count in comparison.counts.items())
            lines.append(f"{self._library.name_of(against_key)}, against the round before it: {counts}")
            for change in changes[:MAX_ROWS]:
                was = f", was {change.was_severity}" if change.was_severity else ""
                page = f", p. {change.page}" if change.page else ""
                lines.append(f"- {change.verdict}: [{change.severity}{was}] {change.description}{page}")
                if change.page:
                    # a risk that is gone was read in the earlier document
                    pages.append((base_key if change.verdict == "fixed" else against_key, change.page))

        return ToolResult(
            "\n".join(lines) or "No document appears in both rounds.", f"Compared two rounds: {moved} changes", pages
        )

    # --- what we would rather it said -------------------------------------

    def _playbook(self, topic: str = "") -> ToolResult:
        found = playbook.look_up(str(topic))
        if not found:
            titles = ", ".join(position.title for position in playbook.positions())
            return ToolResult(f"The playbook has nothing on {topic!r}. It covers: {titles}", f"Playbook: nothing on “{topic}”")

        text = "\n\n".join(
            f"{position.title}\nAsk for: {position.prefer}\nAccept: {position.fallback}\nRefuse: {position.refuse}"
            for position in found
        )
        return ToolResult(f"{playbook.NOTICE}\n\n{text}", f"Checked the playbook: {', '.join(p.title for p in found)}")
