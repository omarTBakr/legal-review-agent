"""
Which of ten kinds a risk belongs to.

The model names a risk's category in its own words, and across the 510 CUAD
contracts it used 2,045 different ones: "termination", "early termination",
"exit rights". Useful on one risk, useless as a heading. This puts each under
one of ten fixed headings, so a list of seventy risks can be read by topic.

Rules rather than a model call: the same words always land in the same group,
it costs nothing, and it works on advice that was stored before groups existed.
"""

import re

OTHER = "Other terms"

# Tried in order, and the first match wins, so the specific comes before the
# general: "liability insurance" is liability, "licence fee" is money.
RULES = (
    (
        "Exclusivity and competition",
        r"exclusiv|compet|solicit|disparag|territor|freedom to trade|most favou?red|first refusal|restrictive cov",
    ),
    (
        "Liability and indemnity",
        r"liab|indemn|damage|warrant|insur|remed|guarant|sue\b|hold harmless|representation|\brisk of loss|\bcap\b",
    ),
    (
        "Money and payment",
        r"money|pay|pric|\bfees?\b|cost|\btax|expens|royalt|compensat|commission|minimum|revenue|profit"
        r"|financ|invoice|security interest|charges|remunerat|penalt|set.?off"
        r"|refund|credit|purchase commit|currency|\brent\b|dividend",
    ),
    (
        "Confidentiality, data and audit",
        r"confiden|data|privacy|audit|record|inspect|information|disclos|publicity|report|security",
    ),
    (
        "Ownership and licences",
        r"intellectual|\bip\b|licen[cs]|patent|trade ?mark|copyright|source code|escrow|ownership|brand|rights in work",
    ),
    (
        "Ending and renewing",
        r"terminat|renew|\bterm\b|surviv|duration|expir|\bexit|insolven|default|breach|suspen|cancel|wind.?down|\bcure|bankrupt",
    ),
    (
        "Control and transfer",
        r"assign|transfer|control|consent|approv|governance|subcontract|unilateral|amend|variation|modif"
        r"|chang|discretion|authorit",
    ),
    (
        "Law and disputes",
        r"\blaw\b|jurisdiction|disput|arbitrat|litigat|venue|jury|force majeure|third.?part|regulat|complian"
        r"|legal|waiver|statut|claims|enforc|injunct|corrupt|limitation period|conflict of interest",
    ),
    (
        "Delivery and performance",
        r"perform|service|deliver|suppl|quality|accept|obligation|scope|support|maint|operation|commitment|inventory|personnel"
        r"|staff|employ|schedule|milestone|marketing|cooperat|product|manufactur|forecast|logistic|training|recall|returns",
    ),
)
GROUPS = (*(name for name, _ in RULES), OTHER)

_COMPILED = tuple((name, re.compile(pattern)) for name, pattern in RULES)
# standard closing clauses, whatever else their name happens to contain
_BOILERPLATE = re.compile(
    r"entire agreement|severab|counterpart|interpret|\bdefin|further assurance|\bnotices\b|\bexecution"
    r"|\bformation|incomplete|redact|missing"
)


def risk_group(category: str) -> str:
    """The heading a risk is listed under, or "Other terms" when nothing fits."""
    words = category.lower().replace("_", " ")
    if _BOILERPLATE.search(words):
        return OTHER

    return next((name for name, pattern in _COMPILED if pattern.search(words)), OTHER)
