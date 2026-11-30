# EduLens Companion for Android

EduLens helps students from primary through high school and their families with home study. The concept report proposes a first student pilot for ages 13 and up with equivalent fractions. Use an adult and fictional work for the hardware rehearsal. Standard camera-equipped Ray-Ban Meta glasses provide spoken tutoring. Meta Ray-Ban Display can also show the model. [Meta wearer guidance](https://www.meta.com/ai-glasses/ray-ban-meta-gen-2/) · [Beta readiness](../docs/engineering/meta-glasses-beta.md#release-sequence)

The development build and simulator evidence are available in this workspace. [Android ARM64 package](../review/android/edulens-rayban-prototype-arm64.apk) · [Test evidence](../docs/engineering/meta-glasses-beta.md#prototype-evidence)

## Set up the prototype

1. Pair camera-equipped Ray-Ban Meta glasses or Meta Ray-Ban Display with Meta AI on the Android phone. Update the glasses and Meta AI. Enable Developer Mode and the **Speech** capability for your application in the Wearables Developer Center. Both wearable camera and microphone permission are required. Speech in SDK 1.1.0 is experimental. Confirm access for your integration and test market. [Meta developer FAQ](https://developers.meta.com/wearables/faq/) · [Meta speech requirements](https://github.com/meta/meta-wearables-dat-android/blob/73193a6faa0dcd651b12cd8ebb47b9e6dc14bfc4/plugins/mwdat-android/skills/speech/SKILL.md)
2. Install an offline English voice in Android's text-to-speech settings. Connect the glasses as a Bluetooth media output. EduLens will ask you to select that output during setup.
3. From the repository root, install the Python requirements. Set `OPENAI_API_KEY` in the computer’s local `.env` for live page reading and guided questions. The spoken built-in example, visual and independent check also work without a model key. Start the server and check that `/health` shows `glasses_model` as `gpt-realtime-2.1` and `glasses_key_configured` as true. The first live turn checks actual model access. [Python setup](../README.md#local-setup)

   ```sh
   .venv/bin/python -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers --ws-max-size 524288
   ```

4. Connect the developer phone to the computer with Android Debug Bridge (ADB). For USB, enable USB debugging and accept the computer on the phone. Android 11 or later also supports pairing the phone to Android Studio using **Wireless debugging** on the same Wi-Fi. Once `adb devices` lists the phone, install the development-signed ARM64 APK and forward the service port. On a fresh checkout, build from source as described below. [Android wireless pairing](https://developer.android.com/tools/adb#wireless) · [Reverse port forwarding](https://developer.android.com/develop/ui/views/layout/webapps/access-local-server)

   ```sh
   adb devices
   adb install -r review/android/edulens-rayban-prototype-arm64.apk
   adb reverse tcp:8000 tcp:8000
   ```

5. Open **EduLens Companion**, connect with Meta AI and allow Nearby devices if Android asks. Grant access to the **glasses camera** and **glasses microphone**. Under **Tutor call name**, keep **EduLens** or enter the name you want to say, such as **Nova** or **Coach Maya**. Select your **Glasses speakers** and enable hands-free mode. A display-capable pair also offers **In-lens teaching cues**. The glasses announce readiness, and you can put the phone away. To rename the tutor later, disable hands-free mode and edit the same field. The phone remembers the name when you reopen the app.

## Learn by voice

| Say this through the glasses | What happens |
| --- | --- |
| “Nova, why is one half the same as two quarters?” | The call name starts a lesson. The model reads recent camera views and asks you to confirm the question. Say “yes” or tell it the reading is wrong. Say “use the example” to use the built-in example. |
| “How can I explain that?” | The tutor offers a question or demonstration for a parent. It answers a student's own follow-up directly. |
| “Replay the model”, “slow down the model”, “hide the model” | Display glasses replay the comparison, allow more time between steps, or clear the lens. The spoken explanation works on standard glasses. “Slow down” adjusts the voice. |
| “My turn” | The lens clears. The tutor asks a fresh fraction question and then how you worked it out. Say “skip” to pass on the explanation, or “end the check” to return to help. |
| “Check what I remember” | The tutor rotates to a different question after a previous recorded check. Use this on another day to test recall. |
| “Wait”, “say that again” | Stop the tutor's speech or repeat the last reply. You can interrupt by asking a follow-up. |
| “End lesson” or “pause camera” | The camera and the lesson stop. The glasses return to voice standby. “Turn off Nova” also stops hands-free listening. |

## Learner records and replacement devices

Without a learner key the companion saves the last report on this phone. On the prepared development machine, a private rehearsal key lives in `data/user_profiles/edu-lens-rehearsal/learner-key.txt`. A fresh checkout needs its own key. For the recovery rehearsal, enable the private record service on the development computer before starting or restarting the server. Set `EDULENS_RECORD_DB` to a file in a private directory. Set `EDULENS_RECORD_KEY_HASHES` to a comma-separated list of SHA-256 digests, one per synthetic learner. Generate a separate random key for each using the following local command. Keep the key privately for entry on the phone and put only its digest in server configuration.

```sh
python3 -c 'import hashlib,secrets; key=secrets.token_urlsafe(32); print("Learner key", key); print("Server digest", hashlib.sha256(key.encode()).hexdigest())'
```

1. With hands-free mode off, open **Learner record**, enter the key and choose **Open and restore record**. Select school level, practice goal and preferred support. The teaching language for this rehearsal is English. Each learner has a separate key and history. Open the intended learner before enabling hands-free mode.
2. After a lesson the phone saves the report locally, then attempts to sync. **Waiting to save to learner record** means the upload is pending. **Saved to learner record** means the service acknowledged the save. If the app process restarts, re-enter the key in record settings to reconnect. Unsynced changes stay on the original phone.
3. On a replacement phone, install the companion, connect to the same development server and open the same learner key. Confirmed preferences and reports appear. Pair the replacement glasses during setup. A private server with the same database and authorized key must be available. This build connects through ADB.
4. Review a home-practice report on the companion. **Mark result for review** records a family correction. **Export this report** opens Android’s document picker for one report. **Delete report** removes it locally and queues its removal from the learner record. Changes reach other phones when they next sync. A closed learner record can be reopened with the same key. No teacher or school receives a report automatically.

## What leaves the glasses

The glasses announce when the camera starts. Only a live lesson streams compressed video through the phone to the EduLens server. The server decodes it in memory. While armed, the companion listens for the selected call name using Meta’s speech capability. On a page-reading or guided turn, the server sends recognized words and up to three page images from the last four seconds to OpenAI’s Realtime WebSocket. Guided follow-ups can include up to four previous model exchanges that finished playing. The independent check sends no words or images to OpenAI. A later guided question can send a new view of written answers still on the page. Android sends recognized words rather than raw microphone audio to the model. Android uses its offline voice for playback. [OpenAI Realtime WebSocket](https://developers.openai.com/api/docs/guides/realtime-websocket)

A learner record contains a school stage, preferences and structured home-practice observations. It stores the topic, counts, independent questions offered in a session, whether their answers matched and whether the wearer responded to the explanation prompt. Camera frames, transcripts and the quality of the spoken reasoning are outside this record. Deleting a stored report leaves an identifier to prevent old devices from uploading it again. Confirm the provider’s account data controls and the reviewed child-safety arrangements before a family trial. [Under-18 API guidance](https://developers.openai.com/api/docs/guides/safety-checks/under-18-api-guidance)

## Build and test

Install Node.js and Android Studio with the Android SDK and Java runtime. Set `ANDROID_HOME` and `JAVA_HOME`. Use Android API 29 or newer and a phone supported by the current Meta AI app. To use a registered integration, set `MWDAT_APPLICATION_ID` and `MWDAT_CLIENT_TOKEN` before prebuild. The package is `ai.edulens.student`, with the `edulens` URL scheme.

```sh
cd mobile
npm ci
npx expo prebuild --platform android --no-install
npm run typecheck
cd android
NODE_ENV=production ./gradlew :app:assembleRelease -PreactNativeArchitectures=arm64-v8a
./gradlew :edulens-glasses:connectedDebugAndroidTest
```

The installable output is `app/build/outputs/apk/release/app-release.apk`. Native tests use Meta's Mock Device Kit, a test audio output and an Android emulator. From the repository root run `.venv/bin/python -m pytest tests/api -q --no-cov` for the server tests.

To verify the complete stream with synthetic learning material, start the local server from the repository root. It runs the glasses route and a simulated OpenAI Realtime endpoint that checks the actual decoded page image and the page-reading and guided-tutoring instructions before replying. This test runs without a cloud key.

```sh
.venv/bin/python -m uvicorn tests.api.glasses_emulator:app --host 127.0.0.1 --port 18949 --no-proxy-headers --ws-max-size 524288
```

In a second terminal with the emulator connected, run the same wearable tests against that server.

```sh
adb reverse tcp:18949 tcp:18949
cd mobile/android
./gradlew :edulens-glasses:connectedDebugAndroidTest -Pandroid.testInstrumentationRunnerArguments.lessonEndpoint=ws://127.0.0.1:18949/api/v1/glasses/live
```

The standard-glasses test locks Android, starts by voice, interrupts an explanation and checks the saved report. The Display test also checks delivery of a fraction diagram. Physical optical and acoustic checks belong to the first field trial. [Beta plan](../docs/engineering/meta-glasses-beta.md)


The storage recovery test uses the real record service and two disposable learner keys. In an isolated Android emulator, run `ai.edulens.glasses.LearningRecordTest` with the instrumentation arguments `recordKey`, `siblingKey`, `recordStamp` (a fresh positive millisecond timestamp) and `recordMode=save`. Clear the test package’s data on that emulator and run the same test with the same keys and timestamp and `recordMode=restore`. The test verifies the confirmed entry and preferences, the missing unconfirmed entry, sibling isolation, a correction and deletion. Use the test package `ai.edulens.glasses.test` for this rehearsal.
