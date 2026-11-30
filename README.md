# EduLens

**A glasses-based home tutor for students from primary school through high school and their families.**

EduLens helps a student understand the work in front of them and try a new problem independently. Families should be able to get routine homework help without arranging a private tutor. Higher education and independent adult study are future directions. The proposed first student pilot is deliberately small: equivalent fractions for ages 13 and up. Physical testing starts with an adult and invented schoolwork. [Product overview](concept_note.md) · [Meta wearer guidance](https://www.meta.com/ai-glasses/ray-ban-meta-gen-2/)

## Try the first lesson

1. In the Android companion, pair the glasses, select their speakers and choose a tutor call name. An optional private learner record keeps practice across sessions. Put the phone away.
2. Look at a sample page and say, “Nova, why is one half the same as two quarters?” The tutor reads back the question. Say “yes” if it read the right problem. You can also ask to use the built-in example.
3. On Meta Ray-Ban Display, the lens first shows half of a bar shaded, then compares it to two quarters with the same shaded length. Standard Ray-Ban Meta glasses provide the full spoken explanation. The wearer can interrupt, replay, slow or hide the teaching aid.
4. Say “my turn.” The model clears and the tutor asks a fresh question, keeps hints off and invites an explanation. Say “end lesson.” The parent report distinguishes the help heard from the unaided answer. On a later day, say “check what I remember” for a different question.
5. The phone handles configuration, monitoring and reports. A development learner key lets a family preview, flag, export or delete a report and restore confirmed records after a device change. Without a learner key, the phone retains the most recent local report. [Android build and setup](mobile/README.md) · [Working features and beta gaps](docs/engineering/meta-glasses-beta.md)

The Meta Wearables Device Access Toolkit supplies camera views and recognized speech. For page reading and guided follow-ups, the lesson server sends recognized words and selected page images to OpenAI **GPT-Realtime-2.1** over its Realtime WebSocket. Android speaks the returned sentences through the glasses. The independent check runs entirely on the lesson server and keeps its answers out of model history. Live model access, physical optics and teaching quality still require a field trial. [Model documentation](https://developers.openai.com/api/docs/models/gpt-realtime-2.1)

## Local setup

Use Python 3.11 or later. The mobile client also requires Node.js, npm, and an Expo-compatible device or emulator.

```bash
git clone https://github.com/addressanup/edu_lens.git
cd edu_lens
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Set `OPENAI_API_KEY` on the server for the glasses hardware check. The browser demo and older text and image endpoints use `LLM_PROVIDER`, which defaults to DeepSeek in the example. Optional audio and security dependencies are listed in `requirements_audio.txt` and `requirements_security.txt`.

Start the backend:

```bash
python -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers --ws-max-size 524288
```

- Browser demo: <http://127.0.0.1:8000/demo>
- API documentation: <http://127.0.0.1:8000/docs>
- Health endpoint: <http://127.0.0.1:8000/health>

With no provider key, the glasses can rehearse the built-in lesson, and the server serves the demo and API docs. Live page reading and cloud tutoring report unavailable. Child profiles require a configured database.

The hardware setup guide covers the native Android build and its development connection over USB or paired Wi-Fi. [Hardware setup](mobile/README.md)

The paired Android companion owns live monitoring and home-practice reports. The optional rehearsal record service uses a private database on the development computer. The separate parent app is an older prototype.

## Repository map

| Path | Purpose |
| --- | --- |
| `src/api/` | REST API, WebSocket connections, and live tutoring sessions |
| `src/ai/` | AI providers, tutoring, reasoning, personalization, and safety |
| `src/vision/` | OCR, handwriting, and visual processing |
| `src/audio/` | Speech recognition, speech synthesis, and audio processing |
| `src/observation/` | Scene analysis and intervention logic |
| `mobile/` | Android glasses setup, live monitor and session reports |
| `app/` | Parent companion prototype. Its entry explains where local reports are available. |
| `web/` | Browser demo |
| `configs/` | Subsystem configuration |
| `tests/` | Automated tests |
| `docs/` | Technical documentation and engineering history |

The root `agents/`, `orchestrator/`, `core/`, `templates/`, and `cli.py` belong to the development orchestration scaffold retained in the repository. The EduLens application code lives under `src/`; the scaffold is not the product.

## Development checks

The local gate also exercises the audio modules. Install the audio and development dependencies in the activated environment. PyAudio needs PortAudio development headers (Homebrew package `portaudio` on macOS).

```bash
pip install -r requirements_audio.txt -r requirements-dev.txt
make test-gate
```

The gate covers unit, API, AI, safety, and audio suites. Additional integration and performance suites live under `tests/`. Project checks run locally.

## Product direction

See [the product overview](concept_note.md) for the intended audience, experience, and development priorities. Historical specifications and engineering reports describe earlier milestones and may not reflect the current product direction.
