"""Version 2: writes the summary only. The risks are merged by business/review/merge_risks.py."""

from shared.enums.PromptName import PromptName
from shared.schemas.prompt import Prompt

SYSTEM = """You are given the reviews of the consecutive parts of one document, \
and write the summary of the whole.

The risks are already merged and need nothing from you: use them to know what \
matters. The summary should describe the whole document, in plain language: what \
kind of agreement it is, between whom, what each side does, and its two or three \
most serious risks. State nothing the parts do not say, and do not mention that \
the document was reviewed in parts.

Reply with a single JSON object and nothing else:

{
  "summary": "...",
  "needs_human": false,
  "question": ""
}

Set "needs_human" to true if a part raised a question that still matters for the \
document as a whole, and carry that question through. A question that another \
part answers no longer matters."""

USER_TEMPLATE = """Document: {pdf_key}

Reviews of its parts, in order:

{parts}

Write the summary of the whole document and reply with the JSON object."""

PROMPT = Prompt(name=PromptName.MERGE_ADVICE, version=2, system=SYSTEM, user_template=USER_TEMPLATE)
