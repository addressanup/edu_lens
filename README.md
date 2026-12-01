# EduLens

EduLens is a local Android homework tutor. The companion sends recent worksheet views and spoken questions over a paired loopback connection. The server handles practice checks locally and uses OpenAI Realtime for page reading and guided questions.

## Local setup

Use Python 3.11 or newer and Node.js. Run these commands from the repository root.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
(cd mobile && npm ci)
make test-gate
make serve
```

Set server credentials in an ignored `.env`. Use `adb reverse tcp:8000 tcp:8000` on the Android phone. The only routes are `GET /health`, the lesson WebSocket at `/api/v1/glasses/live` and the private record sync at `POST /api/v1/learning-record/sync`. See the [Android setup guide](mobile/README.md).

## Lesson and records

The 13+ pilot covers numeric and algebraic fractions, ratios, and one- and two-step linear equations. Confirm the worksheet readback, ask for guidance, then say “my turn”. To switch worksheets during a lesson, point the camera at the new worksheet and say “read my new page”. Independent answers and explanations are checked locally. A returning learner gets a fresh parallel question after reviewing a gap, or a transfer question after at least three days when the answer and method matched. The existing parent report shows reasoning outcomes, elapsed days on retention checks and the camera source.

Set `EDULENS_RECORD_DB` and `EDULENS_RECORD_KEY_HASHES` to enable private record sync. After a server backup is restored, the updated companion replaces its confirmed history with the server’s copy and sends pending local edits. If another device changes learner preferences while the form is open, load the current preferences before saving. Without a learner key the companion keeps its most recent guest lesson. The reproducible three-learner rehearsal uses a temporary server, three disposable keys and a new SQLite database.

```sh
.venv/bin/python -m pytest tests/api/test_two_lessons.py -q -s --no-cov
```

## Live model benchmark

Set `OPENAI_API_KEY` on the server and run the commands below. Each run starts its own loopback server, reads 20 distinct local worksheet JPEGs and sends the same recognized-question text as the Android client. The reference answer is used only by the scorer. The fixtures exercise printed expressions, including negative values and missing terms. They are synthetic pages.

```sh
.venv/bin/python scripts/eval_pages.py
EDULENS_REALTIME_MODEL=gpt-realtime-2.1-mini .venv/bin/python scripts/eval_pages.py
```

The default model is `gpt-realtime-2.1`. The harness reports exact readbacks out of 20 and median and nearest-rank p95 time from the question to the complete page readback. For each correct readback it also asks for one spoken operation and its operand. Each must match the fixture’s expected first step or a mathematically equivalent operation. The report includes the spoken words for each miss, including answers outside the requested format. This check measures first-step accuracy. It prices actual provider usage by modality, including cached input. The 15-minute estimate assumes **three page reads and twelve guided questions**. Local checks add no model cost. A pass requires at least 18 correct readbacks, a matching first step on every correctly read page, median read time below 2,500 ms and projected cost at most $0.35. Exit code 1 signals a missed or incomplete measurement. Exit code 2 means the key is missing.

The health response contains aggregate token cost, calls without usable billing details, and latency over the last 1,024 turns. Telemetry stores only counts, durations and cost. [OpenAI token pricing](https://developers.openai.com/api/docs/pricing)
