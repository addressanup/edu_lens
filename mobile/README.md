# Android companion

## Build and connect

Use an Android phone running API 29 or newer, Android Studio and Node.js. Set `ANDROID_HOME` to the Android SDK and `JAVA_HOME` to the Android Studio Java runtime. For a registered Meta integration, set `MWDAT_APPLICATION_ID` and `MWDAT_CLIENT_TOKEN` before prebuild.

```sh
cd mobile
npm ci
npx expo prebuild --platform android --no-install
npm run typecheck
cd android
NODE_ENV=production ./gradlew :app:assembleRelease -PreactNativeArchitectures=arm64-v8a
adb install -r app/build/outputs/apk/release/app-release.apk
adb reverse tcp:8000 tcp:8000
```

Start the local tutor with `make serve` on the computer. Set the computer’s `OPENAI_API_KEY` for worksheet reading and guided follow-ups. Built-in examples and independent practice run on the server without a model key.

## Two ways to try the same worksheet

- **Glasses.** Pair the glasses in Meta AI, enable the Speech capability for the integration and grant glasses camera and microphone permission. In the companion, select the glasses audio output and enable hands-free mode. An offline English Android voice plays the tutor. Say “EduLens, read the problem” to start and “end lesson” to stop.
- **Phone stand.** Place the rear camera above the worksheet. Choose **Start phone-stand lesson** and allow camera access. The phone sends one JPEG per second while the lesson is visible. Tap **Speak** on devices with on-device English speech recognition (Android 12+), or type the same question. Responses appear on screen and can play through an installed offline English voice. Tap **End lesson**, type or say “end lesson”, or leave the activity to close the camera and save the report.

For an A/B rehearsal, use the same fictional worksheet and spoken request with each setup. Use separate fresh learner keys to compare first attempts or one shared key to test transfer across devices. Each report labels its source. The glasses send HEVC video and the phone sends JPEG frames. Both use the same local lesson logic, page reader and record service.

Confirm the readback before asking for guidance. The tutor stays with the confirmed worksheet. After an independent question, it offers “review earlier practice” if a previous lesson is due for review. For a built-in problem say “use the example”, “ratio example”, “algebraic fraction example” or “equation example”. Say “my turn” for a fresh question. The tutor asks for your reasoning after recording your answer. Say “end the check” to leave independent practice.

## Private learner records

Create a private directory and set `EDULENS_RECORD_DB` to a SQLite filename inside it. Set `EDULENS_RECORD_KEY_HASHES` to the comma-separated SHA-256 digests of your learner keys. You can generate one locally with the command below. Enter the key in **Learner record → Open and restore record**.

```sh
python3 -c 'import hashlib,secrets; k=secrets.token_urlsafe(32); print(k, hashlib.sha256(k.encode()).hexdigest(), sep="\n")'
```

The phone saves each structured report before syncing. The bearer key stays in memory. Re-enter it after restarting the app to sync pending changes. Family corrections, deletion and export are available from the existing report. Reports contain item IDs, scores, reasoning categories, counts, source and timestamps. A new device restores confirmed reports with the same key. Later syncs fetch changed reports, family flags and deletions. Open **Browse lesson history** to select an older report.

During page reading and guided follow-up, the server sends recognized words and up to three recent worksheet images to the model. Independent practice stays local. The device and server handle these images in memory. Use an adult and fictional pages for hardware rehearsals.

## Native integration tests

From the repository root, run the fixture server in one terminal and the tests on a disposable emulator in another.

```sh
.venv/bin/python -m uvicorn tests.api.glasses_emulator:app --host 127.0.0.1 --port 18949 --no-proxy-headers --no-access-log
adb reverse tcp:18949 tcp:18949
cd mobile/android
./gradlew :edulens-glasses:connectedDebugAndroidTest -Pandroid.testInstrumentationRunnerArguments.class=ai.edulens.glasses.WearableLessonTest -Pandroid.testInstrumentationRunnerArguments.lessonEndpoint=ws://127.0.0.1:18949/api/v1/glasses/live
```

The phone-stand integration test uses the emulator’s rear camera and a fresh synthetic learner record on the real server. Reverse port 8000, configure the test key digest and a disposable database, then run the instrumented test with `class=ai.edulens.glasses.PhoneStandTest` and `phoneStandKey` set to the disposable key. It restores a seven-day-old glasses attempt, answers a retention question on the phone and checks the synced report.
