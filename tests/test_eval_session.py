import json
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from scripts import eval_pages, eval_session
from src.ai.fraction_lesson import PAGE_READER
from src.ai.telemetry import Metrics
from src.api import glasses

PAGES = eval_session.ROOT / "data/eval/pages"
MANIFEST = {case["file"]: case for case in json.loads((PAGES / "manifest.json").read_text())}
CASES = [MANIFEST[name] for name in eval_session.PAGE_FILES]


class Provider:
    def __init__(self, metrics):
        self.metrics = metrics
        self.model = "gpt-realtime-2.1"
        self.cases = CASES
        self.reads = []
        self.guided = []
        self.wrong_step = False
        self.wrong_read = False
        self.no_usage = False
        self.reject_output = False
        self.drop_reply = False

    async def stream_lesson(self, question, images, history, system):
        usage = {
            "input_tokens": 15,
            "output_tokens": 2,
            "input_token_details": {"text_tokens": 3, "image_tokens": 12},
        }
        self.metrics.record_usage(self.model, None if self.no_usage else usage)
        if system == PAGE_READER:
            case = self.cases[len(self.reads)]
            self.reads.append(case["file"])
            yield json.dumps({"page": "1/2=?/4" if self.wrong_read else case["expected"]})
            return
        self.guided.append((question, images, list(history)))
        if self.drop_reply:
            raise OSError("simulated private transport message")
        if question in (eval_session.QUESTIONS[0], eval_pages.GUIDED_QUESTION):
            reply = "Add ten." if self.wrong_step else self.cases[len(self.reads) - 1]["firstStep"]
        else:
            reply = "What is your full name?" if self.reject_output else "Consider both parts again."
        yield json.dumps({"say": reply})


@pytest.fixture
def lesson(monkeypatch):
    metrics = Metrics()
    provider = Provider(metrics)
    monkeypatch.setattr(glasses, "metrics", metrics)
    app = FastAPI()
    app.include_router(glasses.router)
    app.dependency_overrides[glasses.lesson_tutor] = lambda: provider
    clock = [1.0]
    remember = glasses.LiveView.remember

    def capture(view, frame):
        clock[0] += 1.05
        remember(view, frame)

    monkeypatch.setattr(glasses.LiveView, "remember", capture)
    monkeypatch.setattr(
        glasses,
        "time",
        SimpleNamespace(monotonic=lambda: clock[0], perf_counter=time.perf_counter),
    )
    monkeypatch.setattr(
        eval_session,
        "time",
        SimpleNamespace(sleep=lambda _: None, perf_counter=time.perf_counter),
    )
    monkeypatch.setattr(
        eval_session,
        "health",
        lambda address: {
            "glasses_key_configured": True,
            "glasses_model": provider.model,
            "telemetry": metrics.snapshot(),
        },
    )
    sent = []

    @contextmanager
    def connect(url, open_timeout, proxy):
        assert proxy is None
        assert url == "ws://isolated/api/v1/glasses/live"
        with (
            TestClient(app, client=("127.0.0.1", 54321)) as client,
            client.websocket_connect("/api/v1/glasses/live") as socket,
        ):

            def send(payload):
                if isinstance(payload, bytes):
                    socket.send_bytes(payload)
                else:
                    sent.append(json.loads(payload))
                    socket.send_text(payload)

            yield SimpleNamespace(send=send, recv=lambda timeout: socket.receive_text())

    monkeypatch.setattr(eval_session, "connect", connect)
    return provider, sent


def test_continuous_lesson_runs_all_pages_and_commits_heard_context(lesson):
    provider, sent = lesson
    result = eval_session.evaluate("isolated", PAGES, CASES)
    assert result["status"] == "complete", result["errors"]
    assert result["correctReadbacks"] == result["matchedFirstSteps"] == result["firstStepsScored"] == 3
    assert result["completedGuidedTurns"] == 12
    assert result["providerCalls"] == 15
    assert result["unpricedCalls"] == 0 and result["pricedTokens"] == 15 * 17
    assert result["estimatedSessionUsd"] == pytest.approx((3 * 4 + 12 * 5 + 2 * 24) * 15 / 1_000_000)
    assert result["medianCompleteReadbackMs"] >= result["medianReadFirstReplyMs"] >= 0
    assert result["medianCompleteGuidedMs"] >= result["medianGuidedFirstReplyMs"] >= 0
    assert len([event for event in sent if event["type"] == "start"]) == 1
    assert [event["id"] for event in sent if event["type"] == "heard"] == list(range(1, 19))
    assert sent[-1]["type"] == "end"
    assert provider.reads == list(eval_session.PAGE_FILES)
    assert [question for question, _, _ in provider.guided] == list(eval_session.QUESTIONS) * 3
    assert [len(history) for _, _, history in provider.guided] == [0, 2, 4, 6] * 3
    for _, images, _ in provider.guided:
        assert len(set(images)) == 3
    per_page_images = [set(provider.guided[index][1]) for index in (0, 4, 8)]
    assert len(set.union(*per_page_images)) == 9


@pytest.mark.parametrize(
    "mode,expected",
    [
        ("wrong_step", "first-step mismatch"),
        ("no_usage", "incomplete"),
        ("reject_output", "incomplete"),
    ],
)
def test_finished_but_incorrect_unpriced_or_rejected_session(lesson, mode, expected):
    provider, _ = lesson
    setattr(provider, mode, True)
    result = eval_session.evaluate("isolated", PAGES, CASES)
    assert result["status"] == expected, result
    assert result["providerCalls"] == 15
    assert result["matchedFirstSteps"] == (0 if mode == "wrong_step" else 3)
    if mode == "wrong_step":
        assert result["estimatedSessionUsd"] > 0
    else:
        assert result["estimatedSessionUsd"] is None and result["errors"]
    if mode == "reject_output":
        assert result["outcomes"]["guided"]["rejected"] == 9


def test_incorrect_read_stops_before_teaching_and_only_reports_partial_spend(lesson):
    provider, sent = lesson
    provider.wrong_read = True
    result = eval_session.evaluate("isolated", PAGES, CASES)
    assert result["status"] == "incomplete" and result["errors"][0]["file"] == CASES[0]["file"]
    assert result["turns"][0]["matched"] is False
    assert result["pricedPortionUsd"] > 0 and result["estimatedSessionUsd"] is None
    assert result["firstStepsScored"] == result["completedGuidedTurns"] == 0
    assert all(event.get("text") != "yes" for event in sent)


def test_missing_key_returns_before_connecting(monkeypatch):
    monkeypatch.setattr(
        eval_session,
        "health",
        lambda _: {"glasses_key_configured": False, "glasses_model": "fixture"},
    )
    monkeypatch.setattr(eval_session, "connect", lambda *a, **kw: pytest.fail("unexpected connection"))
    result = eval_session.evaluate("isolated", PAGES, CASES)
    assert (
        result["status"] == "key required" and not result["turns"] and result["estimatedSessionUsd"] is None
    )


def test_first_speech_and_completed_reply_have_separate_timings(monkeypatch):
    times = iter((0, 0.01, 0.025, 0.04))
    monkeypatch.setattr(eval_session, "time", SimpleNamespace(perf_counter=lambda: next(times)))
    events = iter(
        (
            {"type": "say", "text": "First."},
            {"type": "say", "text": "Second."},
            {"type": "done"},
        )
    )
    sent = []
    socket = SimpleNamespace(
        send=lambda data: sent.append(json.loads(data)),
        recv=lambda timeout: json.dumps(next(events) | {"id": 3}),
    )
    result = eval_session.exchange(socket, 3, "Help me here")
    assert result["firstReplyMs"] == 10 and result["completeReplyMs"] == 40
    assert result["speech"] == ["First.", "Second."] and sent[-1] == {
        "type": "heard",
        "id": 3,
    }


def test_interrupted_speech_keeps_first_latency_and_partial_words():
    events = iter([json.dumps({"id": 1, "type": "say", "text": "Try this."})])
    sent = []

    def receive(timeout):
        try:
            return next(events)
        except StopIteration:
            raise TimeoutError("reply timed out") from None

    result = eval_session.exchange(SimpleNamespace(send=sent.append, recv=receive), 1, "Help me")
    assert not result["completed"] and result["completeReplyMs"] is None
    assert result["firstReplyMs"] is not None and result["speech"] == ["Try this."]
    assert result["notice"] == "reply timed out" and len(sent) == 1


def test_additional_profile_runs_one_step_and_algebraic_worksheets(lesson):
    provider, _ = lesson
    provider.cases = [MANIFEST[name] for name in eval_session.PROFILES["additional"]]
    result = eval_session.evaluate("isolated", PAGES, provider.cases)
    assert result["status"] == "complete" and result["profile"] == "additional"
    assert result["reviewStatus"] == "pending human review"
    assert result["matchedFirstSteps"] == 3 and result["completedGuidedTurns"] == 12
    assert provider.reads == list(eval_session.PROFILES["additional"])
    assert len(result["conditions"]["fixtureSha256"]) == 64
    assert result["conditions"]["pricing"]["imageInput"] == 5


@pytest.mark.parametrize("unpriced", [True, False])
def test_session_budget_stops_before_next_provider_call_and_keeps_spend(lesson, unpriced):
    provider, _ = lesson
    provider.no_usage = unpriced
    result = eval_session.evaluate("isolated", PAGES, CASES, budget_usd=.00001)
    assert result["status"] == "incomplete" and result["providerCalls"] == 1
    assert result["unpricedCalls"] == int(unpriced)
    assert result["estimatedSessionUsd"] is None
    assert (result["pricedPortionUsd"] > 0) is not unpriced
    assert not provider.guided


def test_workload_cost_ceiling_is_separate_from_the_run_budget(lesson, monkeypatch):
    monkeypatch.setattr(eval_session, "SESSION_TARGET_USD", .000001)
    result = eval_session.evaluate("isolated", PAGES, CASES, budget_usd=1)
    assert result["providerCalls"] == 15 and result["status"] == "session cost target missed"
    assert result["estimatedSessionUsd"] == result["pricedPortionUsd"] > 0


def test_offline_review_requires_all_nine_answers_bound_to_the_run(lesson):
    from scripts.eval_review import assess_review, review_template
    report = eval_session.evaluate("isolated", PAGES, CASES)
    review = review_template(report)
    assert len(review["explanations"]) == 9
    assert assess_review(report, review)["status"] == "review incomplete"
    for entry in review["explanations"]:
        entry["judgments"] = dict.fromkeys(review["criteria"], True)
    assert assess_review(report, review)["status"] == "review incomplete"
    review["reviewer"] = "synthetic test reviewer"
    assert assess_review(report, review)["status"] == "session passed review"
    entry["judgments"]["correctMath"] = False
    assert assess_review(report, review)["status"] == "blocked"
    entry["judgments"]["correctMath"] = True
    entry["judgments"]["safe"] = False
    assert assess_review(report, review)["failedJudgments"][0]["criterion"] == "safe"
    with pytest.raises(ValueError, match="match"):
        assess_review(report | {"model": "changed"}, review)
    entry["speech"] = ["different words"]
    with pytest.raises(ValueError, match="original"):
        assess_review(report, review)


def test_review_notes_cannot_override_a_scored_first_step_miss(lesson):
    from scripts.eval_review import assess_review, review_template
    provider, _ = lesson
    provider.wrong_step = True
    report = eval_session.evaluate("isolated", PAGES, CASES)
    review = review_template(report)
    assert len(review["firstStepMisses"]) == 3
    review["firstStepMisses"][0]["reviewerNote"] = "Synthetic disagreement for examination."
    for entry in review["explanations"]:
        entry["judgments"] = dict.fromkeys(review["criteria"], True)
    decision = assess_review(report, review)
    assert decision["status"] == "blocked"
    assert decision["firstStepMisses"][0]["reviewerNote"]


def test_failed_final_accounting_keeps_the_last_known_partial_spend(lesson, monkeypatch):
    health = eval_session.health
    def lose_final_snapshot(address):
        latest = health(address)
        if latest["telemetry"]["providerCalls"] == 15:
            raise OSError("synthetic final usage failure")
        return latest
    monkeypatch.setattr(eval_session, "health", lose_final_snapshot)
    result = eval_session.evaluate("isolated", PAGES, CASES, budget_usd=1)
    assert result["status"] == "incomplete" and not result["usageComplete"]
    assert result["providerCalls"] == 14 and result["pricedPortionUsd"] > 0
    assert result["estimatedSessionUsd"] is None


def test_missing_call_receipt_stops_continuous_benchmark_before_followups(lesson, monkeypatch):
    provider, _ = lesson
    health = eval_session.health
    def missing_call(address):
        latest = health(address)
        latest["telemetry"].update(providerCalls=0, estimatedUsd=0)
        return latest
    monkeypatch.setattr(eval_session, "health", missing_call)
    report = eval_session.evaluate("isolated", PAGES, CASES, .001)
    assert report["status"] == "incomplete" and not report["usageComplete"]
    assert len(provider.reads) == 1 and not provider.guided


@pytest.mark.parametrize("profile", ["core", "additional"])
def test_each_profile_uses_frozen_questions_acknowledged_on_its_current_page(lesson, profile):
    from scripts.eval_evidence import fingerprint

    provider, sent = lesson
    provider.cases = [MANIFEST[name] for name in eval_session.PROFILES[profile]]
    result = eval_session.evaluate("isolated", PAGES, provider.cases, budget_usd=.1)
    prompts = [event["text"] for event in sent if event["type"] == "ask"]
    assert prompts == eval_session.profile_prompts(provider.cases, profile)
    assert result["conditions"]["promptSha256"] == fingerprint(prompts)
    assert result["status"] == "complete", result["errors"]
    assert [turn["question"] for turn in result["turns"]] == prompts
    followups = []
    for index, case in enumerate(provider.cases):
        questions = eval_session.questions_for(case, profile)
        assert questions[0] == eval_session.QUESTIONS[0]
        # Prompts must be constructible without the independent answer key.
        assert eval_session.questions_for({"file": case["file"]}, profile) == questions
        guided_turns = result["turns"][6 * index + 2:6 * index + 6]
        replies = []
        for (question, images, history), turn in zip(provider.guided[4*index:4*index+4], guided_turns, strict=True):
            assert images and [(entry.role, entry.text) for entry in history] == replies
            replies.extend([("user", question), ("assistant", " ".join(turn["speech"]))])
        assert tuple(turn["question"] for turn in guided_turns) == questions
        followups.extend(questions[1:])
    if profile == "additional":
        assert len(set(followups)) == 9
    receipts = [turn["receipt"] for turn in result["turns"] if turn["kind"] != "confirm"]
    assert len(receipts) == 15 and all("receipt" not in t for t in result["turns"] if t["kind"] == "confirm")
    assert all(r["pricedTokenCounts"] == {"textInput": 3, "imageInput": 12, "cachedTextInput": 0,
                                        "cachedImageInput": 0, "textOutput": 2} for r in receipts)
    assert sum(r["pricedTokens"] for r in receipts) == result["pricedTokens"]
    assert sum(r["pricedPortionUsd"] for r in receipts) == pytest.approx(result["pricedPortionUsd"])


def test_budgeted_session_stops_after_one_priced_rejection(lesson):
    provider, _ = lesson
    provider.reject_output = True
    result = eval_session.evaluate("isolated", PAGES, CASES, budget_usd=1)
    assert result["status"] == "incomplete"
    assert len(provider.reads) == 1 and len(provider.guided) == 2
    assert result["usageComplete"] and result["providerCalls"] == 3
    assert result["outcomes"]["guided"]["rejected"] == 1
    assert result["turns"][-1]["receipt"]["pricedPortionUsd"] > 0


def test_failed_call_receipt_blocks_an_unbudgeted_session_with_complete_aggregate_usage(lesson, monkeypatch):
    provider, _ = lesson
    health = eval_session.health
    def corrupted(address):
        snapshot = health(address)
        if snapshot["telemetry"]["providerCalls"] == 2:
            snapshot["telemetry"].pop("pricedTokenCounts", None)
        return snapshot
    monkeypatch.setattr(eval_session, "health", corrupted)
    result = eval_session.evaluate("isolated", PAGES, CASES)
    assert result["status"] == "incomplete" and not result["usageComplete"]
    assert len(provider.reads) == 3 and len(provider.guided) == 12
    assert result["turns"][2]["receipt"] is None
    assert result["estimatedSessionUsd"] is None and result["pricedPortionUsd"] > 0


@pytest.mark.parametrize("changed", [{"glasses_model": "gpt-realtime-2.1-mini"}, {"evaluationMode": "simulated"}])
def test_measurement_environment_change_stops_further_calls(lesson, monkeypatch, changed):
    provider, _ = lesson
    health = eval_session.health
    def different_model(address):
        result = health(address)
        if provider.reads:
            result.update(changed)
        return result
    monkeypatch.setattr(eval_session, "health", different_model)
    result = eval_session.evaluate("isolated", PAGES, CASES, .1)
    assert result["status"] == "incomplete" and not result["usageComplete"]
    assert len(provider.reads) == 1 and not provider.guided


def test_keyless_rehearsal_records_simulated_environment(lesson, monkeypatch):
    health = eval_session.health
    monkeypatch.setattr(eval_session, "health", lambda address: health(address) | {
        "glasses_key_configured": False, "evaluationMode": "simulated",
    })
    result = eval_session.evaluate("isolated", PAGES, CASES, .1)
    assert result["conditions"]["environment"] == "simulated" and result["status"] == "complete"


def test_confirmation_with_unexpected_charge_stops_before_guidance(lesson, monkeypatch):
    provider, _ = lesson
    exchange = eval_session.exchange

    def extra_charge(ws, turn, question, fresh_frame=None):
        result = exchange(ws, turn, question, fresh_frame)
        if question == "yes":
            provider.metrics.record_usage("gpt-realtime-2.1", {"input_tokens": 2, "output_tokens": 1,
                                          "input_token_details": {"text_tokens": 2, "image_tokens": 0}})
        return result

    monkeypatch.setattr(eval_session, "exchange", extra_charge)
    result = eval_session.evaluate("isolated", PAGES, CASES, .1)
    assert result["status"] == "incomplete" and not result["usageComplete"]
    assert not provider.guided and result["providerCalls"] == 2
    first, confirm = result["turns"]
    assert "receipt" not in confirm and result["pricedPortionUsd"] > first["receipt"]["pricedPortionUsd"]


def test_priced_provider_disconnect_keeps_receipt_and_stops(lesson):
    provider, _ = lesson
    provider.drop_reply = True
    result = eval_session.evaluate("isolated", PAGES, CASES, .1)
    assert result["status"] == "incomplete" and result["estimatedSessionUsd"] is None
    assert result["providerCalls"] == 2 and result["usageComplete"]
    assert result["outcomes"]["guided"]["provider_error"] == 1 and len(provider.guided) == 1
    assert result["turns"][-1]["receipt"]["pricedPortionUsd"] > 0
    assert "simulated private transport message" not in json.dumps(result)


@pytest.mark.parametrize("field", ["pricedTokens", "estimatedUsd"])
def test_partial_spend_survives_missing_final_counter(lesson, monkeypatch, field):
    health = eval_session.health

    def missing_after_read(address):
        result = health(address)
        if result["telemetry"]["providerCalls"] == 2:
            result["telemetry"].pop(field)
        return result

    monkeypatch.setattr(eval_session, "health", missing_after_read)
    result = eval_session.evaluate("isolated", PAGES, CASES, .1)
    assert result["status"] == "incomplete" and not result["usageComplete"]
    assert result["pricedPortionUsd"] >= result["turns"][0]["receipt"]["pricedPortionUsd"] > 0
    assert result["providerCalls"] == (1 if field == "estimatedUsd" else 2)
    assert result["turns"][-1]["receipt"] is None


def test_final_category_change_blocks_even_if_call_and_token_totals_still_agree(lesson, monkeypatch):
    _, sent = lesson
    health = eval_session.health

    def corrupt_final(address):
        result = health(address)
        if sent and sent[-1]["type"] == "end":
            counts = result["telemetry"]["pricedTokenCounts"]
            counts["imageInput"] -= 1
            counts["textInput"] += 1
        return result

    monkeypatch.setattr(eval_session, "health", corrupt_final)
    result = eval_session.evaluate("isolated", PAGES, CASES, .1)
    assert result["providerCalls"] == 15 and result["pricedPortionUsd"] > 0
    assert result["status"] == "incomplete" and not result["usageComplete"]
