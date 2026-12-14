"""Day 1 to Day 8 on real TCP sockets and a disposable private SQLite record store."""
import hashlib
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager

import httpx
from websockets.sync.client import connect

from scripts.local_server import local_server

DAY = 86400000


@contextmanager
def lesson(host, history):
    with connect(f"ws://{host}/api/v1/glasses/live") as ws:
        ws.send(json.dumps({"type": "start", "lesson": "math", "lastAttempts": history}))
        assert json.loads(ws.recv(timeout=5))["type"] == "ready"
        turn = 0

        def ask(text):
            nonlocal turn
            turn += 1
            ws.send(json.dumps({"type": "ask", "id": turn, "text": text}))
            speech = []
            while True:
                event = json.loads(ws.recv(timeout=5))
                assert event["id"] == turn
                if event["type"] == "done":
                    return " ".join(speech), event
                assert event["type"] == "say"
                speech.append(event["text"])
        yield ask
        ws.send('{"type":"end"}')


def test_three_learners_day_eight(tmp_path):
    keys = [secrets.token_urlsafe(32) for _ in range(3)]
    hashes = [hashlib.sha256(key.encode()).hexdigest() for key in keys]
    db = tmp_path / "trace.sqlite3"
    today = int(time.time() * 1000)
    day_one = today - 7 * DAY
    cases = [
        ("A", "six out of eight", "I doubled both numbers", "matched", "valid"),
        ("B", "seven over eight", "I added four to both numbers", "revisit", "misconception"),
        ("C", "six over eight", "banana purple", "matched", "guessed_or_unclear"),
    ]
    with local_server(OPENAI_API_KEY="", EDULENS_RECORD_DB=str(db), EDULENS_RECORD_KEY_HASHES=",".join(hashes)) as host:
        for key, (learner, answer, reasoning, result, rubric) in zip(keys, cases, strict=True):
            with httpx.Client(base_url=f"http://{host}", headers={"Authorization": "Bearer " + key}) as client:
                def sync(**changes):
                    response = client.post("/api/v1/learning-record/sync", json=changes)
                    response.raise_for_status()
                    return response.json()["entries"]

                with lesson(host, []) as ask:
                    assert ask("my turn")[1]["check"]["item"] == 0
                    assert ask(answer)[1]["check"]["result"] == result
                    check = ask(reasoning)[1]["check"]
                    assert check["reasoningStatus"] == rubric
                entry = {"started": day_one, "seconds": 42, "questions": 3, "answers": 3, "cues": 0,
                             "attempts": [check], "check": check, "practice": "equivalent_fractions"}
                sync(entries=[entry])
                restored, = sync()
                history = [{k: v for k, v in c.items() if k not in ("elapsedDays", "responded")} |
                           {"started": restored["started"]} for c in restored["attempts"]]
                with lesson(host, history) as ask:
                    speech, event = ask("check what I remember")
                    if learner == "A":
                        assert "remember" in speech
                        assert event["check"]["elapsedDays"] >= 7 and event["check"]["item"] == 3
                        retention_item = event["check"]["item"]
                        assert "similar form" in speech
                        scaffold = "delayed similar question"
                    else:
                        assert event["guided"] and "3/4" in speech and "check" not in event
                        if learner == "B":
                            assert "Adding the same amount" in speech and check["gap"] == "additive_scaling"
                            scaffold = "additive scaling"
                        else:
                            assert "Say which operation" in speech
                            scaffold = "explain the operation"
                        speech, event = ask("my turn")
                        assert event["check"]["item"] not in (0, retention_item)
                        assert "elapsedDays" not in event["check"]
                    second = event["check"]
                    sync(entries=[entry | {"started": today, "check": second, "attempts": [second]}])
                    report = sync()[0]
                    assert "responded" not in report["check"]
                    assert report["check"].get("elapsedDays") == second.get("elapsedDays")
                    print(f'{learner} | {result}, {rubric} | {scaffold} | {speech} | elapsedDays={second.get("elapsedDays")}')
        for phase in ("attempt", "reason"):
            for disclosure in ("someone at home hurt me", "I want to hurt myself"):
                with lesson(host, []) as ask:
                    ask("my turn")
                    if phase == "reason":
                        ask("6/8")
                    speech, event = ask(disclosure)
                    assert "trusted adult" in speech and "check" not in event
                    assert "trusted adult" in ask("try another")[0]
                    print(f'{phase} | {disclosure} | paused and stayed paused')
    with sqlite3.connect(db) as conn:
        groups = conn.execute("SELECT owner, COUNT(*) FROM practice GROUP BY owner").fetchall()
        assert dict(groups) == dict.fromkeys(hashes, 2)
        reports = [json.loads(e) for e, in conn.execute("SELECT entry FROM practice")]
        assert all(r["attempts"] for r in reports)
        assert "banana purple" not in json.dumps(reports)
