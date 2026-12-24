"""Sampling and scoring the findings CUAD has no annotation for."""

import pytest

from evaluation.layer2_judge.usefulness import UsefulnessVerdict, draw_sample, read_verdict, summarize


def record(number: int, matched: bool = False) -> dict:
    return {
        "document": f"contract {number}",
        "description": f"risk {number}",
        "severity": "high",
        "quote": f"quote {number}",
        "covered_category": "Audit Rights" if matched else "",
    }


def verdict(supported: bool, useful: bool = False, **fields) -> UsefulnessVerdict:
    return UsefulnessVerdict("c", "d", fields.pop("severity", "high"), "q", supported=supported, useful=useful, **fields)


def test_only_unmatched_findings_are_drawn_and_the_draw_repeats():
    records = [record(number, matched=number % 2 == 0) for number in range(40)]
    items = draw_sample(records, 10, 5, seed=1)

    assert len(items) == 15
    assert all(int(item.document.split()[1]) % 2 for item in items)
    assert items == draw_sample(records, 10, 5, seed=1)


def test_a_control_carries_another_contracts_passage():
    controls = [item for item in draw_sample([record(n) for n in range(40)], 10, 5, seed=1) if item.control]

    assert len(controls) == 5
    assert all(item.quote.split()[1] != item.document.split()[1] for item in controls)
    assert len({item.quote for item in controls}) == 5


@pytest.mark.parametrize("raw", [{}, {"supported": "yes", "useful": True}, {"supported": True}])
def test_an_unclear_answer_is_refused_rather_than_guessed(raw):
    with pytest.raises(ValueError):
        read_verdict(raw, verdict(False))


def test_an_unsupported_finding_is_never_useful_and_controls_are_kept_apart():
    report = summarize(
        [
            verdict(True, True, severity_was="correct"),
            verdict(True, False),
            verdict(False, True),
            verdict(True, True, control=True),
            verdict(False, error="timeout"),
        ]
    )

    assert report["supported"]["count"] == 2 and report["supported"]["of"] == 3
    assert report["useful"]["count"] == 1
    assert report["controls_wrongly_supported"]["rate"] == 1.0
    assert report["errors"] == 1


def test_an_empty_run_scores_nothing_rather_than_failing():
    assert summarize([])["useful"]["rate"] == 0.0
