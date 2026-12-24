"""The questions the chat is graded on, drawn from CUAD's held-out contracts."""

import random
from dataclasses import dataclass

from evaluation.cuad.loader import Contract

# asked the way a client would, not in the dataset's own words
QUESTIONS = {
    "Uncapped Liability": "is there anything we would be liable for without any limit?",
    "Cap On Liability": "is there a limit on how much either side can be made to pay?",
    "Liquidated Damages": "is a fixed sum owed if somebody breaks it or ends it early?",
    "Covenant Not To Sue": "do we give up the right to challenge or sue the other side over anything?",
    "Ip Ownership Assignment": "who ends up owning what is created under it?",
    "Joint Ip Ownership": "is any intellectual property owned by both sides together?",
    "Irrevocable Or Perpetual License": "is any licence granted for ever, or one that cannot be taken back?",
    "Unlimited/All-You-Can-Eat-License": "is any licence granted without a limit on how much it is used?",
    "Non-Transferable License": "can the licence be passed on to somebody else?",
    "Termination For Convenience": "can it be ended without giving a reason, and how?",
    "Post-Termination Services": "what still has to be done after it ends?",
    "Renewal Term": "what happens when the first term runs out? Does it renew?",
    "Notice Period To Terminate Renewal": "how much notice stops it from renewing?",
    "Non-Compete": "does it stop anybody from competing?",
    "Exclusivity": "does it tie anybody to dealing only with the other side?",
    "No-Solicit Of Customers": "is anybody barred from approaching the other side's customers?",
    "No-Solicit Of Employees": "is anybody barred from hiring the other side's people?",
    "Non-Disparagement": "is anybody barred from speaking badly of the other side?",
    "Anti-Assignment": "can it be handed over to another company without consent?",
    "Change Of Control": "what happens if one of the companies is sold?",
    "Rofr/Rofo/Rofn": "does anybody have a right of first refusal or first offer?",
    "Most Favored Nation": "is anybody promised terms as good as the best anyone else gets?",
    "Minimum Commitment": "is there a minimum that has to be bought or paid?",
    "Volume Restriction": "is there a limit on how much may be used or ordered before it costs more?",
    "Price Restrictions": "is there a limit on raising or lowering the price?",
    "Revenue/Profit Sharing": "does one side have to share revenue or profit with the other?",
    "Audit Rights": "may one side inspect the other's books or premises?",
    "Source Code Escrow": "is source code deposited with a third party?",
    "Third Party Beneficiary": "can anybody who did not sign it enforce it?",
}


@dataclass(frozen=True)
class Question:
    """One question about one contract, and what CUAD's lawyers marked there: nothing, when it has no such clause."""

    project: str
    document: str
    category: str
    text: str
    passages: tuple[str, ...]


def draw(contracts: list[Contract], present: int, absent: int, per_project: int, seed: int) -> list[Question]:
    """
    `present` questions with a marked answer and `absent` without, each about a different contract.

    The kinds of clause take turns, or the common ones would be all there is.
    """
    order = random.Random(seed)
    free = sorted(contracts, key=lambda contract: contract.title)
    order.shuffle(free)
    kinds = sorted(QUESTIONS)
    order.shuffle(kinds)

    chosen: list[tuple[Contract, str, tuple[str, ...]]] = []
    for wanted, has_it in ((present, True), (absent, False)):
        for turn in range(wanted):
            category = kinds[turn % len(kinds)]
            contract = next(item for item in free if bool(_marked(item, category)) == has_it)
            free.remove(contract)
            chosen.append((contract, category, _marked(contract, category)))

    # mixed, so that a project is not all questions without an answer
    order.shuffle(chosen)

    return [
        Question(f"eval-chat-{seed}-{index // per_project}", contract.title, category, QUESTIONS[category], passages)
        for index, (contract, category, passages) in enumerate(chosen)
    ]


def _marked(contract: Contract, category: str) -> tuple[str, ...]:
    return next((clause.spans for clause in contract.annotated_clauses() if clause.category == category), ())
