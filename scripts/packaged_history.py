"""Exercise report selection, export and learner handoff on a fresh English-language Android emulator."""

import argparse
import hashlib
import json
import re
import secrets
import subprocess
import sys
import uuid
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.local_server import ROOT, local_server
from scripts.measure_history import learner_client, report, require, sync
from scripts.packaged_app_smoke import (
    Emulator,
    Screen,
    bounds,
    find_node,
    fresh_install,
    verify_apk,
)
from scripts.verification_report import same_json


def pair():
    first, second = sorted(str(uuid.uuid4()) for _ in range(2))
    latest = report(1) | {"lessonId": first, "seconds": 9}
    selected = report(0) | {"lessonId": second, "seconds": 13}
    for entry, days, kind in ((latest, 7, "different"), (selected, 4, "similar")):
        entry["check"] = entry["check"] | {"elapsedDays": days, "comparison": kind}
        entry["attempts"] = [entry["check"]]
    return latest, selected


def check_server(client, present, *, flagged=(), removed=()):
    state, _ = sync(client)
    require(same_json(state["entries"], list(present)), "The wrong lesson changed on the record server.")
    require(state["flagged"] == list(flagged), "The wrong lesson was marked for review.")
    require(state["removed"] == list(removed), "Unexpected deletion in the learner record.")
    return state


def check_export(data, selected):
    require(data.get("lessonId") == selected["lessonId"] and data.get("source") == selected["source"]
            and data.get("seconds") == selected["seconds"] and data.get("flagged") is True,
            "The exported report did not match the selected lesson.")
    expected = selected["check"]
    check = data.get("check")
    require(isinstance(check, dict) and data.get("attempts") == [check]
            and all(check.get(k) == expected[k] for k in ("elapsedDays", "comparison", "result", "reasoningStatus")),
            "The export did not preserve the selected follow-up and its result.")


def check_export_contents(data, selected):
    """Account for every value so a key, transcript or another lesson cannot travel in a permitted field."""
    require(isinstance(data, dict), "Expected a single exported report.")
    check_export(data, selected)
    catalog = ROOT / "data/curriculum/practice"
    topics = json.loads((catalog / "school_practice.json").read_bytes())
    questions = {item["id"]: item["display"] for item in json.loads((catalog / "fraction_checks.json").read_bytes())}
    fields = ("lessonId", "started", "source", "seconds", "questions", "answers", "displayed", "heard", "cues", "guided")
    expected = {field: selected[field] for field in fields}
    check = {field: selected["check"][field] for field in ("result", "reasoningStatus", "elapsedDays", "comparison")}
    check["question"] = questions[selected["check"]["item"]]
    # Android JSON can represent an optional null field by omitting it.
    for field in ("gap", "responded"):
        if field in data["check"] or field in selected["check"]:
            check[field] = selected["check"].get(field)
    topic = topics[selected["practice"]]
    expected.update(kind="EduLens home practice", pending=False, flagged=True, check=check, attempts=[check],
                    practice={field: topic[field] for field in ("topic", "activity")})
    require(same_json(data, expected), "The export contains unexpected data or omits part of the confirmed report.")


def unique_fields(pairs):
    fields = dict(pairs)
    require(len(fields) == len(pairs), "Repeated field in the exported report.")
    return fields


def export_digest(device, path):
    columns = device.run("shell", "sha256sum", path).split()
    require(len(columns) == 2 and columns[1] == path and re.fullmatch(r"[0-9a-f]{64}", columns[0]),
            "Could not identify the separate exported report.")
    return columns[0]


@contextmanager
def export_selected(screen, selected):
    # The caller generated this UUID. Never replace or remove a preexisting download.
    path = f"/sdcard/Download/edulens-home-practice-{uuid.UUID(selected['lessonId'])}.json"
    device = screen.emulator
    device.run("shell", "test", "!", "-e", path)
    try:
        screen.tap(screen.wait("Export this report", exact=True, scroll=True))
        picker = ("com.google.android.documentsui", "com.android.documentsui")
        screen.tap(screen.wait("Save", exact=True, packages=picker))
        # The export control is enabled again after the native file operation finishes.
        screen.wait("Export this report", exact=True)
        digest = export_digest(device, path)
        contents = device.run("exec-out", "cat", path)
        check_export_contents(json.loads(contents, object_pairs_hook=unique_fields), selected)
        yield
        require(export_digest(device, path) == digest,
                "Deleting the report also changed or removed the separate export.")
    finally:
        device.run("shell", "rm", "-f", path)
        device.run("shell", "test", "!", "-e", path)


def select_and_delete(screen, client, latest, chosen):
    target = chosen["lessonId"]
    screen.tap(screen.wait("Browse lesson history", exact=True, scroll=True))
    screen.wait("Glasses · 9s")
    screen.tap(screen.wait("Phone stand · 13s"))
    screen.wait("Earlier lesson", exact=True, scroll="up")
    screen.wait("Follow-up after 4 days. Similar to the earlier question.", scroll=True)
    screen.tap(screen.wait("Mark result for review", exact=True, scroll=True))
    screen.wait("Family correction", scroll="up")
    check_server(client, [latest, chosen], flagged=[target])
    with export_selected(screen, chosen):
        screen.tap(screen.wait("Delete report", scroll=True))
        screen.wait("Phone stand · 13s")
        screen.tap(screen.wait("Keep report", exact=True))
        check_server(client, [latest, chosen], flagged=[target])
        screen.tap(screen.wait("Delete report", scroll=True))
        screen.tap(screen.wait("Delete", exact=True))
        screen.wait("This lesson is no longer available", scroll="up")
        screen.tap(screen.wait("Show latest lesson", exact=True, scroll=True))
        screen.wait("Last lesson", exact=True, scroll="up")
        screen.wait("Follow-up after 7 days. Different setting or form from the earlier question.", scroll=True)
        screen.wait("Glasses · 9s", scroll=True)
        return check_server(client, [latest], removed=[target])


def enter_record(screen, key):
    screen.fill_learner_key(key)
    screen.tap(screen.wait("Open and restore record", exact=True, scroll=True))
    screen.wait("Sync learner record", exact=True, scroll=True)
    screen.wait("EduLens Companion", exact=True, scroll="up")


def closed_record_page(root, package, seen):
    """Check the guest controls in reading order, including disabled controls and content after the key."""
    stale = {"Last lesson", "Earlier lesson", "Browse lesson history", "Family correction · This result needs review.",
             "Mark result for review", "Export this report", "Delete report", "Keep as a separate lesson",
             "Discard this phone copy", "Close learner record", "Sync learner record", "Show latest lesson",
             "Review a lesson saved on this phone", "Edit learner preferences", "Load current preferences",
             "Save preferences", "School level", "Practice goal", "Preferred support"}
    field = find_node(root, "Learner key", exact=True, widget="android.widget.EditText", packages=(package,))
    after_key = field is None and "Learner key" in seen
    visible = []
    for node in root.iter("node"):
        if node.get("package") != package:
            continue
        labels = (node.get("text", ""), node.get("content-desc", ""))
        if node is field:
            require(labels[0] in ("", "Learner key"), "The closed learner's key remained in the guest form.")
            seen.add("Learner key")
            after_key = True
        for label in labels:
            require(label not in stale and not label.startswith(("Delete report · ", "Latest topic · ",
                    "Primary school · ", "Middle school · ", "High school · ")),
                    "A closed learner's report or actions remained on the guest screen.")
            if after_key:
                require(label in ("", "Learner key", "Open and restore record"),
                        "Unexpected content remained below the closed learner's key field.")
        rect = bounds(node)
        if rect:
            visible.append((*labels, rect))
            if node.get("class") == "android.widget.Button":
                for label, enabled in (("Close record settings", "true"), ("Open and restore record", "false")):
                    if label in labels:
                        require(node.get("enabled") == enabled, "The guest record form has an incorrectly enabled control.")
                        seen.add(label)
    return visible


def close_record(screen):
    screen.tap(screen.wait("Close learner record", exact=True, scroll=True))
    screen.wait("Use a separate learner key for each student.", scroll=True)
    screen.wait("EduLens Companion", exact=True, scroll="up")
    seen = set()
    previous = None

    def inspect(root):
        nonlocal previous
        visible = closed_record_page(root, screen.package, seen)
        if visible and visible == previous:
            # A downward swipe left all app content at the same coordinates. We reached the bottom.
            require(seen == {"Close record settings", "Learner key", "Open and restore record"},
                    "The guest record form did not show the settings control, empty key and disabled restore button.")
            return root
        previous = visible
        return None

    screen.wait_for("the complete guest form", inspect, scroll=True, timeout=45)


def unchanged(client, expected):
    require(same_json(sync(client)[0], expected), "Switching learners changed a confirmed server record.")


def exercise(device, package, keys, clients):
    first, second = clients
    latest, chosen = pair()
    # An ID and a timestamp alone cannot distinguish these two learners' versions of a report.
    other = report(2) | {"started": latest["started"], "lessonId": latest["lessonId"], "seconds": 37}
    # A restored attempt can predate method grading and lack the optional check summary.
    other["attempts"] = [{"item": other.pop("check")["item"], "result": "matched", "responded": True}]
    sync(first, entries=[latest, chosen])
    sync(second, entries=[other])
    check_server(first, [latest, chosen])
    second_before = check_server(second, [other])
    screen = Screen(device, package)
    try:
        screen.launch()
        screen.tap(screen.wait("Learner record", exact=True, scroll=True))
        enter_record(screen, keys[0])
        first_after = select_and_delete(screen, first, latest, chosen)
        close_record(screen)
        unchanged(first, first_after)
        unchanged(second, second_before)

        enter_record(screen, keys[1])
        screen.wait("Last lesson", exact=True, scroll=True)
        screen.wait("The answer matched. A response was recorded. The method was not graded.", exact=True, scroll=True)
        screen.wait("Phone stand · 37s", scroll=True)
        screen.tap(screen.wait("Mark result for review", exact=True, scroll=True))
        screen.wait("Family correction", scroll="up")
        second_after = check_server(second, [other], flagged=[other["lessonId"]])
        unchanged(first, first_after)
        close_record(screen)
        unchanged(second, second_after)

        enter_record(screen, keys[0])
        screen.wait("Last lesson", exact=True, scroll=True)
        screen.wait("Follow-up after 7 days. Different setting or form from the earlier question.", scroll=True)
        screen.wait("Glasses · 9s", scroll=True)
        screen.wait("Mark result for review", exact=True, scroll=True)
        screen.wait("Confirmed lessons can be restored", scroll=True)
        unchanged(first, first_after)
        unchanged(second, second_after)
    finally:
        screen.close()


def rehearse(device, package):
    keys = (secrets.token_hex(24), secrets.token_hex(24))
    require(keys[0] != keys[1], "The two learners require separate keys.")
    hashes = ",".join(hashlib.sha256(key.encode()).hexdigest() for key in keys)
    with (
        TemporaryDirectory(prefix="edulens-handoff-") as directory,
        local_server(application="scripts.measure_history:create_record_app", ready_path="/openapi.json",
                     EDULENS_RECORD_DB=str(Path(directory) / "record.sqlite3"), EDULENS_RECORD_KEY_HASHES=hashes,
                     OPENAI_API_KEY="", EDULENS_REALTIME_MODEL="", PYTHON_DOTENV_DISABLED="1") as host,
        learner_client(host, keys[0]) as first, learner_client(host, keys[1]) as second,
        device.reverse(8000, host),
    ):
        exercise(device, package, keys, (first, second))
    print("Packaged history and handoff passed two record closes, independent corrections, export cleanup and return.")
    return {"learners": 2, "recordCloses": 2, "firstRecordRestored": True, "sharedLessonIdIsolated": True,
            "exportSurvivedReportDeletion": True, "exportRemoved": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk", required=True, type=Path)
    parser.add_argument("--phone-only", action="store_true", help="require the local phone rehearsal build")
    options = parser.parse_args()
    apk = options.apk.resolve()
    package = verify_apk(apk, phone_only=options.phone_only)
    device = Emulator()
    with fresh_install(device, apk, package):
        rehearse(device, package)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, ET.ParseError, subprocess.SubprocessError, httpx.HTTPError, RuntimeError) as error:
        # UI dumps and adb arguments can contain the disposable learner key.
        if isinstance(error, RuntimeError) and not str(error).startswith("adb failed"):
            sys.exit(str(error))
        sys.exit("An Android or local record operation failed during the packaged history rehearsal.")
