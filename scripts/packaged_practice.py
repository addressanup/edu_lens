"""Exercise a family correction and a returning learner's independent practice in the Android app."""

import re
from dataclasses import dataclass
from enum import Enum

from .measure_history import require, sync
from .packaged_app_smoke import Screen
from .packaged_history import enter_record, unchanged
from .verification_report import same_json


class PracticeStep(Enum):
    """Fixed failure labels. The report must never contain learner input or screen text."""

    SETUP = "practice-setup"
    FIRST = "practice-first-lesson"
    CORRECTION = "practice-correction"
    SWITCH = "practice-switch-record"
    SECOND = "practice-second-lesson"
    REOPEN = "practice-reopen"
    RETURN = "practice-return"
    HISTORY = "practice-history"
    TELEMETRY = "practice-telemetry"
    RESTART = "practice-server-restart"
    RESULT = "practice-result"


@dataclass(frozen=True)
class Lesson:
    turns: tuple[tuple[str, str], ...]
    display: str
    topic: str
    guided: bool
    check: dict


FRACTIONS = Lesson((
    ("use the example", "The example is 1/2=2/4."),
    ("yes", "The shaded part now covers two of four equal pieces."),
    ("my turn", "Your turn, without hints. Three quarters is how many eighths?"),
    ("6", "How did you work it out?"),
    ("I doubled both numbers", "Your answer and method matched."),
), "3/4 = ?/8", "equivalent_fractions", True, {"item": 0, "result": "matched", "reasoningStatus": "valid"})

MIXTURE = Lesson((
    ("ratio example", "The example is 3:4=6:?."),
    ("my turn", "A mix uses two parts red to three parts blue. For six red, how many blue?"),
    ("9", "How did you work it out?"),
    ("skip", "Your answer matched. Let's review the method."),
), "2:3 = 6:?", "ratios", False, {"item": 5, "result": "matched", "reasoningStatus": "guessed_or_unclear"})

RETURN = Lesson((
    ("check what I remember", ("Let's work through the reasoning for 2:3 = 6:?. "
                               "Find how one quantity scales, then apply that same factor to its partner. "
                               "Say which operation you used and why it preserves equality.")),
    ("my turn", ("Try this independent question in a different setting or form. "
                 "Five notebooks cost fifteen dollars. At that rate, how much do fifteen cost?")),
    ("45", "How did you work it out?"),
    ("I tripled both amounts", "Your answer and method matched."),
), "5:15 = 15:?", "ratios", True, {"item": 6, "result": "matched", "reasoningStatus": "valid",
                                     "comparison": "different"})


def typed_turn(screen, words, reply):
    screen.tap(screen.wait("", widget="android.widget.EditText", scroll=True))
    screen.emulator.run("shell", "input", "text", words.replace(" ", "%s"))
    screen.wait(words, widget="android.widget.EditText", exact=True)
    screen.hide_keyboard()
    screen.tap(screen.wait("Send", exact=True, scroll=True))
    screen.wait(reply, scroll="up")


def read_grade(screen, lesson, *, earlier=False, scroll=True):
    screen.wait("Earlier lesson" if earlier else "Last lesson", exact=True, scroll=scroll)
    if lesson.guided:
        screen.wait("With help · Guided reply received.", exact=True, scroll=True)
    screen.wait("Without tutor hints · " + lesson.display, exact=True, scroll=True)
    if "comparison" in lesson.check:
        screen.wait("Different setting or form from the earlier question.", exact=True, scroll=True)
    method = ("Explained a matching method." if lesson.check["reasoningStatus"] == "valid"
              else "The tutor could not verify the method.")
    screen.wait("The answer matched. " + method, exact=True, scroll=True)
    screen.wait("Try at home", exact=True, scroll=True)
    n = len(lesson.turns)
    screen.wait(f"{n} learner turns · {n} tutor replies · {n} shown", scroll=True)


def snapshot(client):
    record, _ = sync(client)
    expected = {"format": 4, "fullSnapshot": True, "profile": None, "profileAccepted": False, "removed": [],
                "reviewDeleted": [], "unconfirmedRemovals": [], "legacyDeleteTokens": {}}
    require(same_json({k: record[k] for k in expected}, expected)
            and type(record["cursor"]) is int and record["cursor"] >= 0, "Unexpected learner state in the practice rehearsal.")
    return record


def saved_grade(record, previous, lesson, began, ended):
    require(len(record["entries"]) == len(previous["entries"]) + 1
            and same_json(record["entries"][1:], previous["entries"]) and record["flagged"] == previous["flagged"]
            and record["cursor"] == previous["cursor"] + 1, "Expected one newly saved, unflagged practice report.")
    entry = record["entries"][0]
    n = len(lesson.turns)
    known = {"questions": n, "answers": n, "displayed": n, "cues": 0, "guided": lesson.guided, "source": "phone_stand",
             "practice": lesson.topic, "check": lesson.check, "attempts": [lesson.check]}
    variable = {"started", "seconds", "heard", "lessonId"}
    require(isinstance(entry, dict) and set(entry) == known.keys() | variable
            and same_json({k: entry[k] for k in known}, known), "The saved lesson differs from the practice shown on the phone.")
    require(entry["lessonId"] not in [old["lessonId"] for old in previous["entries"]]
            and isinstance(entry["lessonId"], str) and re.fullmatch(
        r"[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}", entry["lessonId"]),
        "Expected a fresh Android lesson ID.")
    # Android timestamps use its own wall clock. Speech completion depends on the installed TTS engine.
    require(type(entry["started"]) is int and type(entry["seconds"]) is int and entry["seconds"] > 0
            and began * 1000 <= entry["started"] <= entry["started"] + entry["seconds"] * 1000 < (ended + 1) * 1000
            and type(entry["heard"]) is int and 0 <= entry["heard"] <= n,
            "The practice report has unexpected timing or playback counts.")
    return entry


def practice_and_sync(screen, lesson, client, previous, *, camera_permission=False):
    device = screen.emulator
    began = int(device.run("shell", "date", "+%s"))
    screen.tap(screen.wait("Start phone-stand lesson", exact=True, scroll=True))
    if camera_permission:
        screen.permission("permission_allow_foreground_only_button")
    ready = screen.wait("Camera on. Built-in practice only.")
    invited = "“check what I remember”" in ready.get("text", "")
    if lesson is RETURN:
        require(invited, "The returning learner was not offered earlier practice before entering a question.")
    else:
        require(not invited, "A learner with an empty record was offered another learner's earlier practice.")
    for words, reply in lesson.turns:
        typed_turn(screen, words, reply)
    screen.tap(screen.wait("End lesson", exact=True, scroll=True))
    read_grade(screen, lesson)
    ended = int(device.run("shell", "date", "+%s"))
    screen.tap(screen.wait("Sync learner record", exact=True, scroll=True))
    screen.wait("Confirmed lessons can be restored", scroll="up")
    current = snapshot(client)
    saved_grade(current, previous, lesson, began, ended)
    return current


def exercise(device, package, keys, clients, *, on_step):
    first, second = clients
    before, other = snapshot(first), snapshot(second)
    require(keys[0] != keys[1] and all(s["entries"] == s["flagged"] == [] and s["cursor"] == 0 for s in (before, other)),
            "The practice rehearsal needs two separate, empty learner records.")
    screen = Screen(device, package)
    try:
        screen.launch()
        screen.tap(screen.wait("Learner record", exact=True, scroll=True))
        enter_record(screen, keys[0])
        on_step(PracticeStep.FIRST)
        original = practice_and_sync(screen, FRACTIONS, first, before, camera_permission=True)
        saved = original["entries"][0]
        unchanged(second, other)

        on_step(PracticeStep.CORRECTION)
        device.run("shell", "am", "force-stop", package)
        screen.launch()
        read_grade(screen, FRACTIONS)
        screen.tap(screen.wait("Mark result for review", exact=True, scroll=True))
        screen.wait("Family correction · This result needs review.", exact=True, scroll="up")
        screen.tap(screen.wait("Learner record", exact=True, scroll=True))
        screen.wait("1 pending.", scroll=True)
        # The process lost its key. The correction must stay local until this learner reconnects.
        unchanged(first, original)
        unchanged(second, other)
        enter_record(screen, keys[0])
        screen.wait("Family correction · This result needs review.", exact=True, scroll=True)
        screen.wait("Confirmed lessons can be restored", scroll=True)
        final = snapshot(first)
        require(same_json(final["entries"], [saved]) and final["flagged"] == [saved["lessonId"]]
                and final["cursor"] == original["cursor"] + 1,
                "The synced family correction did not preserve and flag the original practice report.")
        unchanged(second, other)

        on_step(PracticeStep.SWITCH)
        screen.tap(screen.wait("Close learner record", exact=True, scroll=True))
        screen.wait("Use a separate learner key for each student.", scroll=True)
        enter_record(screen, keys[1])
        on_step(PracticeStep.SECOND)
        gap = practice_and_sync(screen, MIXTURE, second, other)
        unchanged(first, final)

        # Return without changing either clock or supplying the earlier worksheet or answer.
        on_step(PracticeStep.REOPEN)
        device.run("shell", "am", "force-stop", package)
        screen.launch()
        read_grade(screen, MIXTURE)
        screen.tap(screen.wait("Learner record", exact=True, scroll=True))
        enter_record(screen, keys[1])
        unchanged(second, gap)
        on_step(PracticeStep.RETURN)
        followup = practice_and_sync(screen, RETURN, second, gap)
        on_step(PracticeStep.HISTORY)
        screen.tap(screen.wait("Browse lesson history", exact=True, scroll="up"))
        screen.tap(screen.wait("Lesson 1 ·", scroll=True))
        read_grade(screen, MIXTURE, earlier=True, scroll="up")
        screen.tap(screen.wait("Show latest lesson", exact=True, scroll=True))
        read_grade(screen, RETURN, scroll="up")
        unchanged(second, followup)
        unchanged(first, final)
    finally:
        screen.close()
    initial = gap["entries"][0]["check"]
    returned = followup["entries"][0]
    return {"typedTurns": 13, "scoredAttempts": 3, "answer": "matched", "method": "valid",
            "restoredAfterRestart": True, "correctionIsolated": True,
            "returnVisit": {"reviewedItem": initial["item"], "initialMethod": initial["reasoningStatus"],
                            "guidedReview": returned["guided"], "followUpItem": returned["check"]["item"],
                            "comparison": returned["check"]["comparison"], "answer": returned["check"]["result"],
                            "method": returned["check"]["reasoningStatus"], "unflaggedReports": len(followup["entries"])}}
