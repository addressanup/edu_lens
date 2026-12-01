import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import eval_pages


PAGES = Path(__file__).resolve().parents[1] / "data/eval/pages"
CASES = json.loads((PAGES / "manifest.json").read_text())


@pytest.mark.parametrize("index,speech,correct", [
    (0, ["Multiply both numbers by four."], True),
    (0, ["Divide by one quarter."], True),
    (0, ["Add four."], False),
    (0, ["Multiply by four.", "Then subtract one."], False),
    (0, ["Multiply by four from the denominator only."], False),
    (10, ["Halve both quantities."], True),
    (10, ["Multiply by 0.5."], True),
    (10, ["Multiply by two."], False),
    (16, ["Subtract five from both sides."], True),
    (16, ["Add negative five to both sides."], True),
    (6, ["Multiply by one-fifth."], True),
    (16, ["Subtract five from the left side."], False),
    (16, ["Divide by two."], False),
    (16, ["Subtract five eighths."], False),
    (16, ["Banana purple."], False),
    (16, [], False),
])
def test_checks_the_entire_spoken_step(index, speech, correct):
    assert eval_pages.matches_first_step(speech, CASES[index]) is correct


@pytest.mark.parametrize("bad_turns", [0, 1, 20])
def test_benchmark_requires_correct_guidance_on_every_read_page(monkeypatch, bad_turns):
    pages = iter(enumerate(CASES))
    calls = 0
    def connect(*args, **kwargs):
        index, case = next(pages)
        return nullcontext(SimpleNamespace(index=index, case=case, send=lambda data: None,
                                           recv=lambda timeout: '{"type":"ready"}'))
    def health(address):
        return {"glasses_key_configured": True, "glasses_model": "fixture", "telemetry": {
            "providerCalls": calls, "estimatedUsd": calls * .001, "unpricedCalls": 0}}
    def ask(ws, turn, text):
        nonlocal calls
        if turn == 2:
            return ["Confirmed."], True, 10
        calls += 1
        if turn == 1:
            return [f"I read {ws.case['expected']}. Is that right?"], True, 500
        assert text == eval_pages.GUIDED_QUESTION
        action, operand = ws.case["firstStep"].split()
        speech = f"{action} by {operand}" if action in {"multiply", "divide"} else f"{action} {operand}"
        return ["Multiply by zero." if ws.index < bad_turns else speech], True, 500

    monkeypatch.setattr(eval_pages, "health", health)
    monkeypatch.setattr(eval_pages, "connect", connect)
    monkeypatch.setattr(eval_pages, "ask", ask)
    result = eval_pages.evaluate("isolated", PAGES, CASES)
    assert result["correctReadbacks"] == result["pricedGuidedTurns"] == 20
    assert result["matchedFirstSteps"] == 20 - bad_turns and len(result["missedFirstSteps"]) == bad_turns
    assert (result["status"] == "pass") is (bad_turns == 0)
