"""Follow five independent checks across the lesson socket, format 4 restore and a later lesson."""

import json
from contextlib import contextmanager
from uuid import uuid4

import pytest

from src.ai.catalog import CHECKS
from src.ai.worksheet import EXAMPLES
from tests.api import test_glasses, test_learning_records

api = test_glasses.api
record_service = test_learning_records.record_service

DAY = 86_400_000
TODAY = 20_000 * DAY


@pytest.mark.parametrize("age,result,method,expected", [
    (3 * DAY, "asked", None, None),
    (3 * DAY - 1, "matched", "valid", None),
    (3 * DAY, "matched", "valid", "recall"),
    (1, "matched", None, "review"),
    (1, "matched", "guessed_or_unclear", "review"),
    (1, "revisit", "valid", "review"),
    (1, "revisit", "misconception", "review"),
])
def test_phone_offers_only_actionable_earlier_practice(api, monkeypatch, age, result, method, expected):
    client, provider = api
    monkeypatch.setattr("src.ai.fraction_lesson._milliseconds", lambda: TODAY)
    prior = {"started": TODAY - age, "item": 0, "result": result, "reasoningStatus": method}
    with client.websocket_connect(test_glasses.URL) as ws:
        ws.send_json({"type": "start", "source": "phone_stand", "lesson": "math", "scoreVersion": 2,
                      "reportTutorMode": True, "reportEarlierPractice": True, "lastAttempts": [prior]})
        ready = {"type": "ready", "tutorMode": "live_configured"}
        if expected:
            ready["earlierPractice"] = True
        assert ws.receive_json() == ready
        if expected:
            reply = test_glasses.exchange(ws, 1, "check what I remember")
            if expected == "recall":
                assert reply[-1]["check"] == {"item": 3, "result": "asked", "comparison": "similar", "elapsedDays": 3}
                assert "guided" not in reply[-1]
            else:
                assert "3/4 = ?/8" in reply[0]["text"]
                assert reply[-1]["guided"] is True and "check" not in reply[-1]
        ws.send_json({"type": "end"})
    assert not provider.calls


@pytest.mark.parametrize("overrides", [
    {"reportEarlierPractice": "true"}, {"reportEarlierPractice": 1}, {"reportEarlierPractice": False},
    {"reportTutorMode": False}, {"lesson": "other"}, {"source": "glasses"},
])
def test_earlier_practice_is_opt_in_and_limited_to_the_phone_math_lesson(api, overrides):
    client, provider = api
    with client.websocket_connect(test_glasses.URL) as ws:
        ws.send_json({"type": "start", "source": "phone_stand", "lesson": "fractions",
                      "reportTutorMode": True, "reportEarlierPractice": True,
                      "lastAttempts": [{"started": 1, "item": 0, "result": "revisit"}]} | overrides)
        expected = {"type": "ready"}
        if overrides.get("source") != "glasses" and overrides.get("reportTutorMode", True):
            expected["tutorMode"] = "live_configured"
        assert ws.receive_json() == expected
        ws.send_json({"type": "end"})
    assert not provider.calls


def test_earlier_gap_beats_a_later_success_but_a_chosen_example_still_takes_priority(api, monkeypatch):
    client, _ = api
    monkeypatch.setattr("src.ai.fraction_lesson._milliseconds", lambda: TODAY)
    history = [{"started": TODAY, "item": 11, "result": "matched", "reasoningStatus": "valid"},
               {"started": TODAY, "item": 0, "result": "matched", "reasoningStatus": "guessed_or_unclear"}]
    with client.websocket_connect(test_glasses.URL) as ws:
        ws.send_json({"type": "start", "source": "phone_stand", "lesson": "fractions",
                      "reportTutorMode": True, "reportEarlierPractice": True, "lastAttempts": history})
        assert ws.receive_json()["earlierPractice"] is True
        test_glasses.exchange(ws, 1, "equation example")
        assert test_glasses.exchange(ws, 2, "yes")[-1]["practice"] == "equations"
        resumed = test_glasses.exchange(ws, 3, "review earlier practice")
        assert "3/4 = ?/8" in resumed[0]["text"]
        assert resumed[-1] == {"type": "done", "id": 3, "guided": True, "practice": "equivalent_fractions"}
        ws.send_json({"type": "end"})


@contextmanager
def lesson(client, attempts=(), *, score_version=None):
    with client.websocket_connect(test_glasses.URL) as ws:
        version = {} if score_version is None else {"scoreVersion": score_version}
        ws.send_json({"type": "start", "lesson": "math", "lastAttempts": list(attempts), **version})
        assert ws.receive_json() == {"type": "ready"}
        yield ws
        ws.send_json({"type": "end"})


def sync(client, key, **changes):
    response = test_learning_records.send_modern(client, key, **changes)
    response.raise_for_status()
    result = response.json()
    assert result["format"] == 4 and result["fullSnapshot"]
    return result


def handshake(state):
    # Model the Android handshake from the server fields. The lesson endpoint receives
    # attempts only. The family can still read the flagged report in the full snapshot.
    return [
        {"started": report["started"], **{k: attempt[k] for k in ("item", "result", "reasoningStatus", "gap") if k in attempt}}
        for report in state["entries"] if report["lessonId"] not in state["flagged"]
        for attempt in reversed(report["attempts"]) if attempt["result"] != "asked"
    ][:24]


def report(started, practice, check, turns):
    return {"lessonId": str(uuid4()), "source": "glasses", "started": started, "seconds": 60,
            "questions": turns, "answers": turns, "guided": True, "practice": practice,
            "cues": 0, "heard": turns, "displayed": 0, "check": check, "attempts": [check]}


@pytest.mark.parametrize("version", [1, 3, "2", 2.0])
def test_only_an_explicit_supported_version_enables_the_comparison(api, monkeypatch, version):
    socket, _ = api
    monkeypatch.setattr("src.ai.fraction_lesson._milliseconds", lambda: TODAY)
    history = [{"started": TODAY, "item": 3, "result": "asked"},
               {"started": TODAY - 3 * DAY, "item": 0, "result": "matched", "reasoningStatus": "valid"}]
    with lesson(socket, history, score_version=version) as ws:
        # A recent unanswered offer changes exposure without masking the earlier three-day check.
        revisit = test_glasses.exchange(ws, 1, "check what I remember")
        assert "similar form" in revisit[0]["text"]
        assert revisit[-1]["check"] == {"item": 4, "elapsedDays": 3, "result": "asked"}


@pytest.mark.parametrize("field", ["check", "attempts"])
def test_restore_cannot_introduce_free_text_or_a_mastery_claim_as_a_comparison(record_service, field):
    phones, (key, _), _ = record_service
    check = {"item": 0, "result": "matched"}
    invalid = check | {"comparison": "mastered"}
    entry = report(TODAY, "equivalent_fractions", check, 2)
    entry[field] = [invalid] if field == "attempts" else invalid
    with phones() as phone:
        assert test_learning_records.send_modern(phone, key, entries=[entry]).status_code == 422
        assert sync(phone, key)["entries"] == []


@pytest.mark.parametrize("score_version", [None, 2], ids=["original", "comparison"])
@pytest.mark.parametrize(("item", "later", "form", "valid", "wrong", "next_method"), [
    (0, 3, "similar form", "I doubled both numbers", "I added four to both numbers", "I tripled both"),
    (5, 6, "different setting or form", "I tripled each quantity", "I doubled both", "I multiplied both by three"),
    (8, 9, "different setting or form", "Eleven minus seven is four", "I subtracted seven from only the left side", "I divided both sides by three"),
    (11, 12, "similar form", "Three times five plus two is seventeen", "I subtracted two then halved it", "I added five then divided by two"),
    (13, 14, "similar form", "I tripled both terms", "I doubled both numbers", "I quadrupled both terms"),
], ids=["fractions", "ratio", "one-step", "two-step", "algebraic"])
def test_scores_survive_restore_and_a_family_correction_changes_later_practice(
        api, record_service, monkeypatch, item, later, form, valid, wrong, next_method, score_version):
    socket, provider = api
    phones, (key, _), _ = record_service
    monkeypatch.setattr("src.ai.fraction_lesson._milliseconds", lambda: TODAY)
    source = CHECKS[item]
    page = EXAMPLES[source["skill"]]
    provider.page_reading = json.dumps({"page": page})

    # Two visits on independently started phones. The newer one earns a method review.
    reports = []
    for days, method, judgment in ((7, valid, "valid"), (4, wrong, "misconception")):
        with lesson(socket) as ws:
            ws.send_bytes(test_glasses.VIDEO)
            assert page in test_glasses.exchange(ws, 1, "Read my worksheet")[0]["text"]
            guided = test_glasses.exchange(ws, 2, "yes")[-1]
            assert guided["guided"]
            assert test_glasses.exchange(ws, 3, "my turn")[-1]["check"] == {"item": item, "result": "asked"}
            assert test_glasses.exchange(ws, 4, str(source["answer"]))[-1]["check"] == {"item": item, "result": "matched"}
            scored = test_glasses.exchange(ws, 5, method)
            check = scored[-1]["check"]
            assert scored[0]["check"] == check
            assert (check["item"], check["result"], check["reasoningStatus"]) == (item, "matched", judgment)
            entry = report(TODAY - days * DAY, guided["practice"], check, 5)
        with phones() as phone:
            sync(phone, key, entries=[entry])
        reports.append(entry)

    with phones() as replacement:
        restored = sync(replacement, key)
        assert restored["entries"] == reports[::-1] and restored["flagged"] == []
        with lesson(socket, handshake(restored), score_version=score_version) as ws:
            review = test_glasses.exchange(ws, 1, "check what I remember")
            assert review[-1]["guided"] and "check" not in review[-1]
            assert source["display"] in review[0]["text"]
        flagged = reports[-1]["lessonId"]
        sync(replacement, key, flagged=[flagged])

    with phones() as replacement:
        restored = sync(replacement, key)
        assert restored["entries"] == reports[::-1] and restored["flagged"] == [flagged]
        comparison = "similar" if form == "similar form" else "different"
        fields = {"item": later, "elapsedDays": 7}
        if score_version == 2:
            fields["comparison"] = comparison
        with lesson(socket, handshake(restored), score_version=score_version) as ws:
            revisit = test_glasses.exchange(ws, 1, "check what I remember")
            assert form in revisit[0]["text"]
            assert revisit[0]["check"] == revisit[-1]["check"] == fields | {"result": "asked"}
            answer = test_glasses.exchange(ws, 2, str(CHECKS[later]["answer"]))
            assert answer[0]["check"] == answer[-1]["check"] == fields | {"result": "matched"}
            final = test_glasses.exchange(ws, 3, next_method)[-1]
            assert final["check"] == fields | {"result": "matched", "reasoningStatus": "valid"}
        today = report(TODAY, final["practice"], final["check"], 3) | {"guided": False}
        sync(replacement, key, entries=[today])
    with phones() as restored_phone:
        final_state = sync(restored_phone, key)
        assert final_state["entries"] == [today, *reports[::-1]]
        assert final_state["flagged"] == [flagged]
        # A pre-comparison client sends the raw saved body for a family correction.
        corrected = sync(restored_phone, key, entries=[final_state["entries"][0]], flagged=[today["lessonId"]])
        assert corrected["entries"] == final_state["entries"]
        assert set(corrected["flagged"]) == {flagged, today["lessonId"]}
    assert len(provider.calls) == 2 and all(call[0] == "Read my worksheet" for call in provider.calls)
