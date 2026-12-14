import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import eval_pages
from src.ai.telemetry import Metrics

PAGES = Path(__file__).resolve().parents[1] / "data/eval/pages"
CASES = json.loads((PAGES / "manifest.json").read_text())
MODEL = "gpt-realtime-2.1-mini"


def record_priced_call(metrics, tokens):
    # Eight text inputs and one output cost as much as nine images on the mini fixture.
    metrics.record_usage(MODEL, {"input_tokens": tokens - 1, "output_tokens": 1,
                                 "input_token_details": {"text_tokens": 8, "image_tokens": tokens - 9}})


def state(metrics):
    return {"glasses_key_configured": True, "glasses_model": MODEL, "telemetry": metrics.snapshot()}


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
    (0, {"multiply by four": "not spoken"}, False),
    (0, "multiply by four", False),
    (0, ["multiply by four", ""], False),
    (0, [True], False),
    (0, None, False),
])
def test_checks_the_entire_spoken_step(index, speech, correct):
    assert eval_pages.matches_first_step(speech, CASES[index]) is correct


@pytest.mark.parametrize("bad_turns", [0, 1, 20])
def test_benchmark_requires_correct_guidance_on_every_read_page(monkeypatch, bad_turns):
    pages = iter(enumerate(CASES))
    metrics = Metrics()
    def connect(*args, **kwargs):
        index, case = next(pages)
        return nullcontext(SimpleNamespace(index=index, case=case, send=lambda data: None,
                                           recv=lambda timeout: '{"type":"ready"}'))
    def health(address):
        return state(metrics)
    def ask(ws, turn, text):
        if turn == 2:
            return ["Confirmed."], True, 10
        record_priced_call(metrics, 1250)
        metrics.record_turn(500, "page" if turn == 1 else "guided", "success")
        if turn == 1:
            return [f"I read {ws.case['expected']}. Is that right?"], True, 500
        assert text == eval_pages.GUIDED_QUESTION
        action, operand = ws.case["firstStep"].split()
        speech = f"{action} by {operand}" if action in {"multiply", "divide"} else f"{action} {operand}"
        return ["Multiply by zero." if ws.index < bad_turns else speech], True, 100 + ws.index

    monkeypatch.setattr(eval_pages, "health", health)
    monkeypatch.setattr(eval_pages, "connect", connect)
    monkeypatch.setattr(eval_pages, "ask", ask)
    result = eval_pages.evaluate("isolated", PAGES, CASES, .04)
    assert result["correctReadbacks"] == result["pricedGuidedTurns"] == 20
    assert result["stopped"] is None and result["pricedPortionUsd"] == .04
    assert result["pricedTokens"] == 50000 and result["usageComplete"]
    assert result["medianGuidedMs"] == 109.5 and result["p95GuidedMs"] == 118
    for index, row in enumerate(result["observations"]):
        receipt = {"pricedTokens": 1250, "pricedPortionUsd": .001, "pricedTokenCounts":
                   {"textInput": 8, "cachedTextInput": 0, "imageInput": 1241, "cachedImageInput": 0, "textOutput": 1}}
        assert row["readReceipt"] == row["guidedReceipt"] == receipt
        assert row["readUsd"] == row["guidedUsd"] == receipt["pricedPortionUsd"]
        assert row["guidedMs"] == 100 + index
    assert result["matchedFirstSteps"] == 20 - bad_turns and len(result["missedFirstSteps"]) == bad_turns
    assert (result["status"] == "pass") is (bad_turns == 0)


def test_short_benchmark_reports_wrong_readback_and_partial_spend_before_budget(monkeypatch):
    metrics = Metrics()
    monkeypatch.setattr(eval_pages, "connect", lambda *args, **kwargs: nullcontext(
        SimpleNamespace(send=lambda data: None, recv=lambda timeout: '{"type":"ready"}')))
    monkeypatch.setattr(eval_pages, "health", lambda address: state(metrics))
    def wrong_read(ws, turn, question):
        record_priced_call(metrics, 5000)
        return ["I read 2/3=4/?. Is that right?"], True, 100
    monkeypatch.setattr(eval_pages, "ask", wrong_read)
    result = eval_pages.evaluate("isolated", PAGES, CASES, budget_usd=.004)
    assert result["pagesRun"] == result["providerCalls"] == 1
    assert result["status"] != "pass" and result["stopped"]
    assert result["estimatedUsdPer15Minutes"] is None and result["pricedPortionUsd"] == .004
    assert [row["file"] for row in result["missedReadbacks"]] == [CASES[0]["file"]]
    assert result["conditions"]["model"] == "gpt-realtime-2.1-mini"


@pytest.mark.parametrize("limit", [0, -1, float("nan"), float("inf")])
def test_invalid_budget_never_opens_a_connection(limit, monkeypatch):
    monkeypatch.setattr(eval_pages, "health", lambda _: pytest.fail("unexpected request"))
    with pytest.raises(ValueError, match="budget"):
        eval_pages.evaluate("isolated", PAGES, CASES, budget_usd=limit)


def test_missing_fixture_set_reports_incomplete_on_the_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(eval_pages.sys, "argv", ["eval_pages.py", "--pages", str(tmp_path), "--budget-usd", "1"])
    monkeypatch.setattr(eval_pages, "local_server", lambda: pytest.fail("unexpected server"))
    assert eval_pages.main() == 1
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "incomplete" and result["pagesRun"] == 0 and result["pageErrors"]


@pytest.mark.parametrize("lost_turn", [1, 3])
def test_missing_call_receipt_stops_short_benchmark_before_another_submission(monkeypatch, lost_turn):
    metrics, sent = Metrics(), []
    monkeypatch.setattr(eval_pages, "connect", lambda *args, **kwargs: nullcontext(
        SimpleNamespace(send=lambda data: None, recv=lambda timeout: '{"type":"ready"}')))
    monkeypatch.setattr(eval_pages, "health", lambda address: state(metrics))
    def answer(ws, turn, _):
        if turn != 2:
            sent.append(turn)
            if turn != lost_turn:
                record_priced_call(metrics, 125)
        return ([f"I read {CASES[0]['expected']}. Is that right?"] if turn == 1 else ["Multiply by four."]), True, 1

    monkeypatch.setattr(eval_pages, "ask", answer)
    report = eval_pages.evaluate("isolated", PAGES, CASES, .001)
    assert sent == ([1] if lost_turn == 1 else [1, 3])
    assert report["pagesRun"] == 1 and not report["usageComplete"] and report["stopped"]
    assert report["pricedPortionUsd"] == (0 if lost_turn == 1 else .0001) and report["estimatedUsdPer15Minutes"] is None


@pytest.mark.parametrize("field,value", [
    ("providerCalls", True), ("providerCalls", 0), ("unpricedCalls", 4), ("unpricedCalls", -1),
    ("estimatedUsd", -.01), ("estimatedUsd", float("inf")), ("estimatedUsd", float("nan")),
    ("estimatedUsd", .1), ("estimatedUsd", "USD"), ("estimatedUsd", 10**600),
])
def test_cumulative_usage_rejects_inconsistent_or_regressed_snapshots(field, value):
    original = {"providerCalls": 2, "unpricedCalls": 1, "estimatedUsd": .2}
    assert eval_pages.cumulative_usage(original, original)
    assert not eval_pages.cumulative_usage(original, original | {field: value})


@pytest.mark.parametrize("fault", ["missing categories", "token reset", "no health", "invalid spend", "reset", "model", "environment"])
def test_lost_receipt_after_guidance_stops_next_submission_and_keeps_spend(monkeypatch, fault):
    metrics = Metrics()
    if fault == "token reset":
        record_priced_call(metrics, 125)
    previous = metrics.snapshot()
    sent = []
    checkpoints = []
    monkeypatch.setattr(eval_pages, "connect", lambda *_, **kw: nullcontext(
        SimpleNamespace(send=lambda data: None, recv=lambda timeout: '{"type":"ready"}')))

    def health(_):
        info = state(metrics)
        if len(sent) == 3:
            if fault == "missing categories":
                del info["telemetry"]["pricedTokenCounts"]
            elif fault == "token reset":
                info["telemetry"]["pricedTokens"] = 0
            elif fault == "no health":
                raise OSError("private host error")
            elif fault == "invalid spend":
                info["telemetry"]["estimatedUsd"] = "unknown"
            elif fault == "reset":
                info["telemetry"] = previous
            elif fault == "model":
                info["glasses_model"] = "different"
            else:
                info["evaluationMode"] = "simulated"
        return info

    def answer(_, turn, _question):
        sent.append(turn)
        if turn != 2:
            record_priced_call(metrics, 125)
        return ([f"I read {CASES[0]['expected']}. Is that right?"] if turn == 1 else ["Multiply by four."]), True, 10

    monkeypatch.setattr(eval_pages, "health", health)
    monkeypatch.setattr(eval_pages, "ask", answer)
    report = eval_pages.evaluate("isolated", PAGES, CASES, .5, on_usage=checkpoints.append)
    assert sent == [1, 2, 3] and report["pagesRun"] == 1
    assert report["stopped"] and not report["usageComplete"] and report["status"] != "pass"
    assert "private host" not in str(report)
    row, = report["observations"]
    assert row["readReceipt"]["pricedPortionUsd"] == row["readUsd"] == .0001
    assert row["guidedReceipt"] is row["guidedUsd"] is None
    assert report["pricedPortionUsd"] == checkpoints[-1]["pricedPortionUsd"]
    assert report["pricedPortionUsd"] == (.0002 if fault in {"missing categories", "token reset", "model", "environment"} else .0001)
    if fault == "token reset":
        assert report["pricedTokens"] is None


def test_priced_but_dropped_reply_updates_the_spend_checkpoint(monkeypatch):
    metrics = Metrics()
    sent, checkpoints = [], []
    monkeypatch.setattr(eval_pages, "connect", lambda *_, **kw: nullcontext(
        SimpleNamespace(send=lambda data: None, recv=lambda timeout: '{"type":"ready"}')))
    monkeypatch.setattr(eval_pages, "health", lambda _: state(metrics))

    def disconnect(_, turn, _question):
        sent.append(turn)
        record_priced_call(metrics, 125)
        raise OSError("private connection label")

    monkeypatch.setattr(eval_pages, "ask", disconnect)
    report = eval_pages.evaluate("isolated", PAGES, CASES, .0001, on_usage=checkpoints.append)
    assert sent == [1] and report["status"] != "pass" and report["usageComplete"]
    assert report["pricedPortionUsd"] == checkpoints[-1]["pricedPortionUsd"] == .0001
    assert "private connection label" not in str(report)
    row, = report["observations"]
    assert row["readCompleted"] is False and row["readReceipt"]["pricedTokens"] == report["pricedTokens"] == 125


def test_unrecognized_environment_stops_before_opening_a_lesson(monkeypatch):
    monkeypatch.setattr(eval_pages, "connect", lambda *a, **kw: pytest.fail("unexpected lesson"))
    monkeypatch.setattr(eval_pages, "health", lambda _: state(Metrics()) | {"evaluationMode": "unknown"})
    with pytest.raises(ValueError, match="environment"):
        eval_pages.evaluate("isolated", PAGES, CASES, .1)


@pytest.mark.parametrize("text,image,output", [(1, 0, 0), (1, 1, 0), (1, 0, 1), (0, 1, 1)])
def test_spoken_worksheet_needs_text_image_and_output_usage_before_another_call(monkeypatch, text, image, output):
    metrics, sent = Metrics(), []
    monkeypatch.setattr(eval_pages, "connect", lambda *_, **kw: nullcontext(
        SimpleNamespace(send=lambda data: None, recv=lambda timeout: '{"type":"ready"}')))
    monkeypatch.setattr(eval_pages, "health", lambda _: state(metrics))

    def answer(_, turn, _question):
        sent.append(turn)
        metrics.record_usage(MODEL, {"input_tokens": text + image, "output_tokens": output,
                                     "input_token_details": {"text_tokens": text, "image_tokens": image}})
        metrics.record_turn(10, "page", "success")
        return [f"I read {CASES[0]['expected']}. Is that right?"], True, 10

    monkeypatch.setattr(eval_pages, "ask", answer)
    report = eval_pages.evaluate("isolated", PAGES, CASES, .35)
    assert sent == [1] and report["stopped"] and not report["usageComplete"]
    assert report["pricedPortionUsd"] == metrics.snapshot()["estimatedUsd"] > 0


def test_projected_cost_includes_the_exact_35_cent_boundary():
    assert eval_pages.projected_cost([.01] * 20, [.02] * 12 + [.04] * 6) == .35
    assert eval_pages.projected_cost([.01] * 20, [.02] * 12 + [.04] * 5 + [.04000001]) > .35
