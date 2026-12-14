"""Exercise the same loopback runner used by the CLI, without a provider or real pages."""

import json
from contextlib import nullcontext
from copy import deepcopy
from io import BytesIO

import pytest

from scripts import eval_candidate as candidate
from scripts import eval_pages, eval_review, eval_session
from scripts import eval_rehearsal as simulator
from scripts.eval_evidence import read_json


def test_keyless_loopback_rehearsal_replays_all_70_calls_but_never_qualifies(tmp_path, monkeypatch, capsys):
    # Poison every proxy path and supply a dummy key to the parent. Neither should reach the child.
    for variable in ("http_proxy", "https_proxy", "all_proxy", "ws_proxy", "wss_proxy", "no_proxy"):
        value = "" if variable == "no_proxy" else "http://127.0.0.1:1"
        monkeypatch.setenv(variable, value)
        monkeypatch.setenv(variable.upper(), value)
    monkeypatch.setenv("OPENAI_API_KEY", "unused-test-placeholder")
    original_server = candidate.local_server

    def server(**options):
        assert options["application"] == "scripts.eval_rehearsal:app"
        assert options["OPENAI_API_KEY"] == "" and options["PYTHON_DOTENV_DISABLED"] == "1"
        return original_server(**options)

    monkeypatch.setattr(candidate, "local_server", server)
    # Keep the captured worksheet and skip waiting for additional camera samples in the fast suite.
    monkeypatch.setattr(eval_session, "present", lambda ws, views: ws.send(views[0]))
    directory = tmp_path / "scripted"
    model = "gpt-realtime-2.1-mini"
    monkeypatch.setattr("sys.argv", ["benchmark", "rehearse", str(directory), "--model", model])
    assert candidate.main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "rehearsal complete" and result["environment"] == "simulated"
    assert result["usageComplete"] and result["pricedPortionUsd"] == .014518
    assert [v["providerCalls"] for v in result["workloads"].values()] == [40, 15, 15]
    assert sum(v["pricedTokens"] for v in result["workloads"].values()) == 14_000
    assert "unused-test-placeholder" not in str(result)
    assert set(result["workloads"]["pages"]["readbacksBySkill"]) == {"algebraic", "fractions", "ratio", "linear", "two_step"}
    for name in ("core", "additional"):
        session = read_json(directory / f"{name}.json")
        assert session["conditions"]["runId"] == result["runId"]
        review = eval_review.review_template(session)
        assert review["environment"] == "simulated"
        assert [len(x["priorExplanations"]) for x in review["explanations"]] == [0, 1, 2] * 3
        review["reviewer"] = "regression test fixture"
        for row in review["explanations"]:
            row["judgments"] = dict.fromkeys(review["criteria"], True)
        assert eval_review.assess_review(session, review)["status"] == "blocked"
        (directory / f"{name}-review.json").write_text(json.dumps(review))
    assert candidate.qualify(directory, model)["status"] == "blocked"
    # Editing only the outer label cannot turn a simulated report into real evidence.
    record = read_json(directory / "measurement.json")
    record.update(environment="live", status="awaiting reviews")
    (directory / "measurement.json").write_text(json.dumps(record))
    assert candidate.qualify(directory, model)["status"] == "blocked"


@pytest.mark.parametrize("rehearsal", [True, False])
def test_mismatched_server_identity_never_starts_a_workload(tmp_path, monkeypatch, rehearsal):
    model = "gpt-realtime-2.1"
    monkeypatch.setattr(candidate, "local_server", lambda **_: nullcontext("isolated"))
    monkeypatch.setattr(eval_pages, "health", lambda _: {"glasses_key_configured": not rehearsal, "glasses_model": model,
                                                        "evaluationMode": "live" if rehearsal else "simulated"})
    monkeypatch.setattr(eval_pages, "evaluate", lambda *a, **kw: pytest.fail("workload opened"))
    result = candidate.measure(tmp_path / "wrong", model, .1, rehearsal=rehearsal)
    assert result["status"] == "incomplete" and result["workloads"] == {}
    assert "environment" in result["error"]


def test_simulator_checks_the_actual_provider_envelope_and_conversation(monkeypatch):
    case = candidate._cases()["additional"][0]
    local = simulator.ScriptedLesson()
    monkeypatch.setattr(simulator, "_fixtures", lambda: {simulator._digest("fixture"): case})

    def send(prompt, *, reading=False):
        current = {"type": "message", "role": "user", "content": [
            {"type": "input_text", "text": prompt}, {"type": "input_image", "image_url": "data:image/jpeg;base64,fixture"}]}
        return {"type": "response.create", "response": {
            "conversation": "none", "output_modalities": ["text"], "max_output_tokens": 1000,
            "input": [*deepcopy(local.exchange), current], "instructions": simulator.PAGE_READER if reading else case["expected"]}}

    read = send(case["query"], reading=True)
    with pytest.raises(ValueError):
        local.reply(read | {"type": "unknown"})
    for invalid in ("assistant", "system"):
        wrong = deepcopy(read)
        wrong["response"]["input"][0]["role"] = invalid
        with pytest.raises(ValueError):
            local.reply(wrong)
    wrong = deepcopy(read)
    wrong["response"]["input"][0]["content"][1]["type"] = "input_text"
    with pytest.raises(ValueError):
        local.reply(wrong)
    assert local.reply(read) == {"page": case["expected"]}
    questions = eval_session.questions_for(case, "additional")
    assert local.reply(send(questions[0])) == {"say": case["firstStep"]}
    with pytest.raises(ValueError, match="follow-up"):
        local.reply(send(questions[2]))
    with pytest.raises(ValueError, match="follow-up"):
        local.reply(send(questions[1] + " " + case["firstStep"]))
    missing_history = send(questions[1])
    missing_history["response"]["input"].pop(0)
    with pytest.raises(ValueError, match="Stale"):
        local.reply(missing_history)
    for prompt in questions[1:]:
        assert local.reply(send(prompt))["say"].startswith("This scripted")
    with pytest.raises(ValueError, match="follow-up"):
        local.reply(send(questions[-1]))


@pytest.mark.parametrize("raw", [b"null", b"[]", b"{}", b"true"])
def test_unusable_health_document_has_a_controlled_failure(monkeypatch, raw):
    monkeypatch.setattr(eval_pages.loopback, "open", lambda *a, **kw: BytesIO(raw))
    with pytest.raises(ValueError, match="health"):
        eval_pages.health("isolated")
