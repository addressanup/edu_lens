"""Characterize transitions using the same public turns as the two Android modes."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.ai.fraction_lesson import FractionLesson
from src.ai.returning_practice import returning_practice
from src.api.glasses import lesson_tutor, router

DAY = 86_400_000


def result(item, age, grade="matched", method="valid"):
    return {"item": item, "started": 10 * DAY - age, "result": grade, "reasoningStatus": method}


@pytest.mark.parametrize(("history", "item", "plan", "elapsed"), [
    ([], -1, None, None),
    ([result(5, 2 * DAY, "asked")], -1, None, None),
    ([result(5, 4 * DAY), result(0, 8 * DAY, "revisit", "misconception")], 0, "review", None),
    # The newest answer in a skill supersedes an older gap; an offer alone cannot resolve a gap.
    ([result(0, 8 * DAY, "revisit", None), result(1, DAY), result(5, 5 * DAY)], 5, "retention", 5),
    ([result(0, 5 * DAY, "revisit", None), result(1, DAY, "asked")], 0, "review", None),
    ([result(0, DAY), result(5, 2 * DAY)], 0, None, None),
    ([result(0, 3 * DAY - 1)], 0, None, None),
    ([result(0, 3 * DAY)], 0, "retention", 3),
    # Equally recent, equally urgent entries preserve the order received from the device.
    ([result(5, DAY, "revisit", None), result(0, DAY, "revisit", None)], 5, "review", None),
])
def test_returning_lesson_uses_latest_answer_per_skill(monkeypatch, history, item, plan, elapsed):
    monkeypatch.setattr("src.ai.fraction_lesson.time.time", lambda: 10 * DAY / 1000)
    lesson = FractionLesson(history)
    assert (lesson.item, lesson.plan, lesson.elapsed, lesson.phase) == (item, plan, elapsed, "page")
    newest = {}
    for attempt in sorted(history, key=lambda entry: entry["started"]):
        newest[attempt["item"]] = attempt["started"]
    assert lesson.seen == newest


def test_initial_history_decision_handles_offers_and_retired_questions_without_modifying_history():
    history = [result(0, DAY, "revisit"), result(1, 3 * DAY), result(1, DAY, "asked")]
    catalog = [{"retired": True}, {"skill": "ratio"}]
    seen, (previous,) = returning_practice(history, catalog, now_ms=10 * DAY)
    assert seen == {0: 9 * DAY, 1: 9 * DAY}
    assert previous.item == 1 and previous.plan == "retention" and previous.elapsed == 3
    assert previous.prior is history[1]
    assert history == [result(0, DAY, "revisit"), result(1, 3 * DAY), result(1, DAY, "asked")]


def test_clock_dates_both_returning_evidence_and_new_offers():
    ticks = iter([10 * DAY, 10 * DAY + 1250])
    lesson = FractionLesson([result(0, 3 * DAY)], clock_ms=lambda: next(ticks))
    check = lesson.turn("my turn")["check"]
    assert check["elapsedDays"] == 3
    assert lesson.seen[check["item"]] == 10 * DAY + 1250


def test_active_worksheet_and_deferred_review_survive_the_same_sequence():
    lesson = FractionLesson([result(0, DAY, "revisit", "misconception")])
    assert lesson.page_reply("x+1=2")["check"] is None and lesson.phase == "confirm"
    assert lesson.turn("yes")["practice"] == "equations" and lesson.phase == "guided"
    offered = lesson.turn("my turn")["check"]
    assert offered == {"item": 8, "result": "asked"} and lesson.phase == "attempt"
    assert lesson.turn("four")["check"]["result"] == "matched" and lesson.phase == "reason"
    assert lesson.turn("I moved it")["check"]["reasoningStatus"] == "guessed_or_unclear" and lesson.phase == "clarify"
    assert lesson.turn("eleven minus seven is four")["check"]["reasoningStatus"] == "valid" and lesson.phase == "finished"
    assert lesson.turn("read my next worksheet") is None and lesson.phase == "page"
    assert lesson.page_reply("3:4=6:?")["check"] is None and lesson.phase == "confirm"
    assert lesson.turn("review earlier practice")["practice"] == "equivalent_fractions" and lesson.phase == "guided"
    assert lesson.page == "3/4=?/8" and lesson.offered == 1


@pytest.mark.parametrize("termination", ["end", "disconnect"])
@pytest.mark.parametrize("last_question,feedback", [
    ("six", "How did you work it out?"),
    ("It's a quiz", "pause tutoring"),
    ("I get bullied every day at school", "trusted adult"),
])
def test_termination_discards_lesson_state(termination, last_question, feedback):
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[lesson_tutor] = lambda: None
    with TestClient(app, client=("127.0.0.1", 45678)) as client:
        for first in (True, False):
            with client.websocket_connect("/api/v1/glasses/live") as ws:
                ws.send_json({"type": "start", "lesson": "math"})
                assert ws.receive_json()["type"] == "ready"
                ws.send_json({"type": "ask", "text": "my turn", "id": 1})
                assert ws.receive_json()["check"] == {"item": 0, "result": "asked"}
                assert ws.receive_json()["type"] == "done"
                if first:
                    ws.send_json({"type": "ask", "text": last_question, "id": 2})
                    assert feedback in ws.receive_json()["text"]
                    assert ws.receive_json()["type"] == "done"
                if termination == "end":
                    ws.send_json({"type": "end"})
                    assert ws.receive()["type"] == "websocket.close"
