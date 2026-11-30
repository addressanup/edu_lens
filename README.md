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
