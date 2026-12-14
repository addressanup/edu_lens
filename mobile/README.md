# Android companion

Both builds are for supervised adult rehearsals with fictional pages. Before launching, open **Lesson controls and privacy** with the second adult. Use the [observer worksheet](../docs/ADULT_REHEARSAL.md) for the selected build, mode and accessibility settings. Keep real learner records off the test server.

End the lesson and disable hands-free mode before sharing the phone. Check the camera indicator. Close the current learner record and confirm that no report or key remains on screen. Close any exported file and remove it from the chosen folder separately. Closing a record retains local work. A failed status check hides the record and lesson launch until a fresh response arrives.

For a verified adult session with built-in practice, follow [Connect for built-in practice](../docs/ADULT_REHEARSAL.md#connect-for-built-in-practice). That command checks the installed APK, starts its own isolated server and manages the Android connection. Skip the manual server and port setup below for that session.

## Build and connect

Use an Android phone running API 29 or newer, Android Studio and Node.js. Set `ANDROID_HOME` to the Android SDK and `JAVA_HOME` to the Android Studio Java runtime. For a registered Meta integration, set `MWDAT_APPLICATION_ID` and `MWDAT_CLIENT_TOKEN` before prebuild.

```sh
cd mobile
npm ci
npx expo prebuild --platform android --no-install
npm run typecheck
npm test
cd android
NODE_ENV=production ./gradlew :app:assembleRelease -PreactNativeArchitectures=arm64-v8a
adb install -r app/build/outputs/apk/release/app-release.apk
adb reverse tcp:8000 tcp:8000
```

Start the local tutor with `make serve` on the computer. Set the computer’s `OPENAI_API_KEY` for worksheet reading and guided follow-ups. Built-in examples and independent practice run on the server without a model key.

## Phone-only rehearsal

Use **EduLens Phone Rehearsal** with an adult, a fictional worksheet and a disposable learner key. It has its own Android package (`ai.edulens.student.phone`), app links and local storage. It can coexist with the ordinary companion. Check the name on the launcher before starting. The apps can still reach the same server record if given the same learner key, and an exported file remains in shared storage. Keep the rehearsal server separate from existing records.

The phone build omits the wearable SDK, capture service, glasses controls and integration settings. It can display earlier reports labeled “Glasses” from a restored test record. It cannot start a glasses lesson. Its camera, speech and model data flows follow the phone-stand instructions below. Use a local test server without a model key for offline practice. Keep the distribution build and any decision on a narrower pilot separate.

Use a fresh source copy with no generated `mobile/android` directory for each build. Expo prebuild can replace an existing native project. From the repository root with Python dependencies installed, select a disposable English-language emulator with a rear camera and run the following commands.

```sh
(cd mobile && npm ci && EDULENS_PHONE_ONLY=1 npx expo prebuild --platform android --no-install)
ANDROID_SERIAL=emulator-5554 make android-phone-checks
```

The checks inspect the final APK and run native tests, a phone lesson and report management. They reject unexpected Android permissions, the companion's app link, Meta settings and known wearable classes or libraries. The normal companion uses `EDULENS_PHONE_ONLY=0` or an unset flag. Distribution signing is disabled for the rehearsal.

Both builds [generate report data](../docs/VERIFICATION.md#curriculum-in-packaged-reports) from the shared curriculum. Keep retired exercise IDs in the source so older reports remain readable. The checks compare the app and test APKs with the display fields in this checkout and reject grading data or unpublished curriculum files.

Run Expo prebuild again when the native path plugin changes. The [compiler path check](../docs/VERIFICATION.md#local-paths-in-android-libraries) looks for local account and checkout names in the APK’s native libraries. If it fails, verify that the mapping is applied before the React Native root plugin and rebuild the affected native targets.

For an ARM64 test handset, use the phone-only prebuild above and build the correct architecture separately if needed.

```sh
(cd mobile/android && EDULENS_PHONE_ONLY=1 NODE_ENV=production ./gradlew :app:assembleRelease -PreactNativeArchitectures=arm64-v8a)
```

The local APK is `mobile/android/app/build/outputs/apk/release/app-release.apk`. For an adult session use the [phone-only measurement instructions](../docs/DEVICE_CHECK.md#local-phone-only-rehearsal). Leave glasses qualification open until the full companion has been tested with the intended hardware.

## Two ways to try the same worksheet

- **Glasses.** Pair the glasses in Meta AI, enable the Speech capability for the integration and grant glasses camera and microphone permission. In the companion, select the glasses audio output and enable hands-free mode. An offline English Android voice plays the tutor. Say “EduLens, read the problem” to start and “end lesson” to stop. Standby switches off after five idle minutes. Enable hands-free mode again to restart it.
- **Phone stand.** Place the rear camera above the worksheet. Choose **Start phone-stand lesson** and allow camera access. The phone sends one JPEG per second while the lesson is visible. Tap **Speak** on devices with on-device English speech recognition (Android 12+), or type the same question. The phone requests microphone permission only when you tap Speak. Responses appear on screen and can play through an installed offline English voice. Tap **End lesson**, type or say “end lesson”, or leave the activity to close the camera and save the report.

The phone releases the rear camera and stops listening and speaking when Android pauses the activity, including during a permission prompt. Returning to the same active lesson restores the preview. A pending Speak request can start once permission is granted and the activity resumes. If Android stops the activity, the lesson ends.

When tutoring pauses for a disclosure or assessment, the camera and phone speech input stay off for the rest of that lesson. Typing and End remain available. End the lesson to finish. Phone reports distinguish replies shown from speech played in full. Older reports show only the totals that were recorded.

For an A/B rehearsal, use the same fictional worksheet and spoken request with each setup. Use separate fresh learner keys to compare first attempts or one shared key to test transfer across devices. Each report labels its source. The glasses send HEVC video and the phone sends JPEG frames. Both use the same local lesson logic, page reader and record service.

Confirm the readback before asking for guidance. For a built-in problem say “use the example”, “ratio example”, “algebraic fraction example” or “equation example”. When the phone says “Built-in practice only”, it still sends camera frames to the local server. Say “yes” for the worked explanation, then “my turn” for a fresh question. Send the answer, wait for the method prompt, explain the method and wait for feedback. Say “end the check” to leave independent practice.

When the learner has an unresolved gap or a delayed check due, the phone stand offers “check what I remember” on its first camera frame. On glasses, say the same phrase to start earlier work. After switching worksheets, “review earlier practice” returns to pending work. A correct answer with a skipped method can prompt review immediately. A correct answer with a verified method becomes due for a delayed check after three full days.

## Private learner records

Before starting, expand **Lesson controls and privacy**. The companion explains how to stop the camera, how guest and synced reports differ, and what happens to exported files. Closing a learner record hides it while retaining local reports and pending work. Keep the phone and exported files private.

Create a private directory and set `EDULENS_RECORD_DB` to a SQLite filename inside it. Set `EDULENS_RECORD_KEY_HASHES` to the comma-separated SHA-256 digests of your learner keys. You can generate one locally with the command below. Enter the key in **Learner record → Open and restore record**.

```sh
python3 -c 'import hashlib,secrets; k=secrets.token_urlsafe(32); print(k, hashlib.sha256(k.encode()).hexdigest(), sep="\n")'
```

The phone saves each structured report before syncing. The bearer key stays in memory. Re-enter it after restarting the app to sync pending changes. Family corrections, deletion and export are available from the existing report. Reports contain item IDs, scores, reasoning categories, counts, source and timestamps. A new device restores confirmed reports with the same key. Later syncs fetch changed reports, family flags and deletions. Open **Browse lesson history** to select an older report. When two lessons started at the same time, check the source and duration. If a report changes while an action is open, review the current report before trying again.

**With help · Guided reply received** records a worked explanation or guided hint. **Without tutor hints** shows the independent question with its answer and method judgments. Older reports can show a recorded response whose method was never graded, or a single saved check. **Try at home** suggests an activity for the report's topic. Starting a lesson checks which earlier work is due. Marking a report for review excludes it from that choice.

A lesson awaiting review stays on this phone. Keep a separate lesson only when it is distinct from the deleted one. Discarding the copy removes only that copy. You can leave it for later. If an old deletion cannot be verified, review the restored history and delete the intended report explicitly. [Record sync and recovery](../docs/RECORD_SYNC.md) explains mixed versions and backup rehearsals.

During page reading and guided follow-up, the server sends recognized words and up to three recent worksheet images to the model. Independent practice stays local. The device and server handle these images in memory. Use an adult and fictional pages for hardware rehearsals.

## Native integration tests

Start a disposable Android emulator with a rear camera. Complete the Android prebuild above and select that emulator's serial from `adb devices`. From the repository root, run the command below, replacing the example serial with yours.

```sh
ANDROID_SERIAL=emulator-5554 make android-gate REPORT=companion-check.json
```

This command compiles the instrumented tests, checks Android lint, builds the release APK and installs the test package on the selected emulator. It runs mock glasses, both camera modes, save and restore, and an interrupted phone lesson. The runner supplies temporary learner keys, a temporary database and local model responses. It resets the test package between runs and restores the emulator's port mappings afterward.

The same command then exercises the installed app. It checks the installation against the APK bytes, confirms which native suites ran and checks that neither APK changed during the run. The optional `REPORT` argument must name a new file. It also works with `make android-phone-checks`. See [verification results](../docs/VERIFICATION.md#packaged-practice-and-the-adult-return-visit) for the limits of emulator evidence. For individual steps use `make android-checks` and `make packaged-check`.

Use `.venv/bin/python scripts/android_checks.py --skip-build` with the same emulator selected to rerun the tests against an existing build and lint report, or `--mobile-dir` to select the mobile directory from a separate build checkout.

The packaged checks require a fresh disposable English-language emulator with no installed companion or retained app data. Each check installs and removes its own release APK. One checks the disclosure at increased text size, declines and retries the camera, rotates with an unsent draft, ends a typed lesson and checks that backgrounding another lesson returns to the report. Microphone permission stays off. The second verifies a selected same-time report, its separate export and a handoff between two records. It expects the Android document picker to save to the default Downloads folder.

The third check runs three built-in lessons over 13 typed turns with zero provider calls. It verifies a fractions grade and an offline family correction on the first record. On the second, the learner gives the correct ratio answer, skips the method, restarts the app and asks for earlier work. The check opens both family reports to verify the earlier gap and the independent follow-up in a different setting. A server restart verifies that both records and the correction persist. All three checks use temporary local services. Leave device port 8000 free. The adult operator and observer complete the physical return visit after at least 72 elapsed hours. [Adult rehearsal guide](../docs/ADULT_REHEARSAL.md#scripted-visits)

## Interruption and upgrade checks

Phone-stand lessons keep the same draft and active connection across rotation and window resizing. When Android speech recognition is unavailable, type the question. A typed turn cancels outstanding recognition. Moving the app into the background ends the lesson and releases the camera. On returning, start a new lesson to resume capture.

After the companion checks have installed the test package, run the [Android history experiment](../docs/ANDROID_HISTORY.md#run-and-verify-a-batch) on the same disposable emulator with a free device port. Give each measurement a fresh `REPORT` path to keep partial results. The experiment tests three sizes, interrupted requests, pending changes across a process restart and scrolling. The workflow includes it on scheduled and manual runs. The [packaged upgrade rehearsal](../docs/UPGRADE_REHEARSAL.md) separately requires two signed APKs with increasing version codes and a trusted certificate fingerprint.

Run `ANDROID_SERIAL=emulator-5554 make packaged-performance` for a [visible report and scroll test](../docs/ANDROID_HISTORY.md#visible-reports-and-scrolling) on a fresh release installation. Nightly and manual runs also include these measurements. Frame counts are diagnostic. Use the target phone and the same display settings when comparing builds.
