# EduLens implementation and verification

14 December 2026 · Local working tree based on `dd9e5b3` · Companion 1.4.0, build 6

The [master plan](MASTER_PLAN.md) describes the starting point. The first implementation covers the four observed failure modes and adds ways to reproduce them. Keep rehearsals to adults and fictional worksheets. The current build is a development candidate. The evidence below does not qualify it for a learner pilot or a production database upgrade.

## Backend boundaries

Run `python -m pytest -q tests/api/test_architecture.py` from the activated development environment. These [checks](../tests/api/test_architecture.py) also run in every `make test-gate`. The shipped service has three operations. The tests match each path, protocol, method and handler, count duplicate registrations and reject extra mounts. The former dashboard and demo have no route. The offline review worksheets run separately.

The checks look for circular imports and prevent the backend from depending on test or rehearsal code. They also import each component in a fresh interpreter. Local [guidance](../src/ai/guidance.py) owns acknowledged conversation history and works without loading the provider client. The [backup checker](../scripts/check_record_backup.py) and sync route share the [record definitions](../src/api/record_models.py) without requiring a web server for backup checks. [Lesson IDs](../src/api/record_ids.py) stay independent of curriculum loading. All four [record formats](RECORD_SYNC.md) remain supported.

## Preserving a rehearsal stop

The [adult rehearsal](ADULT_REHEARSAL.md#stop-a-rehearsal) had two ways to lose an incident. A saved draft could replace the original observation file during a decision check. Reopening the private records without the stopped download could also start a new connection.

The [offline worksheet tests](../tests/test_observer_stop.py) use Node 22 to run the page handlers against fictional data. The worksheet keeps a recorded stop visible and lets the observer save an unfinished visit. The [decision checks](../tests/test_pilot.py) screen the packet, each supplied draft, the lead decision and the supplied private folder. Repeated copies of the same visits do not add to the totals. Changing an earlier draft invalidates the previous lead decision even when the final counts stay the same. The checker verifies the offline page against the source and rejects an incomplete set of originals.

A local Chromium run received ten rapid downloads and no file for the eleventh request. The same thing happened with a plain download link. The worksheet still held the incident. **Check saved copy** now compares the selected file with the current stopped draft without opening it as a replacement. The worksheet keeps its exit warning until a copy matches. An edit invalidates a pending check. Verify downloads on the intended browser even when it displays no warning.

The [launcher checks](../tests/test_rehearsal.py) cover stops before pairing, while connected and on disconnect. They also check a missing APK, an unreadable draft and a connection replaced by another process. The [private folder checks](../tests/test_rehearsal_workspace.py) exercise stop persistence while the server holds its lock. A different packet cannot close these records. An incomplete or damaged private folder cannot reopen.

The [packaged lesson test](../scripts/packaged_app_smoke.py) now verifies the privacy control changes to **Hide lesson controls and privacy** after one tap before trying to scroll. A failed gate reports `notice-disclosure`, `notice-open`, `notice-guidance` or `notice-close`. These fixed labels keep device identifiers and screen contents out of the report.

This follows a phone emulator run that stopped during the lesson. In a focused replay the control appeared in the accessibility tree, the app area stayed black, and the frame count stayed at 10 before and after the tap. After a cold emulator restart the same APK, tap location and graphics setting revealed the help. This does not establish the cause of the freeze. Preserve the failed attempt and verify that the controls respond on the intended phone.

The companion in that run stopped during practice after passing history. The earlier report cannot identify the failing action. The [practice checks](../scripts/packaged_practice.py) now identify setup, each lesson, correction, record switching, reopening and history separately. The [server checks](../scripts/verify_practice.py) distinguish telemetry, restart and the final comparison. A later attempt lost both host emulator processes. Keep these outcomes separate from any successful jobs and run one emulator at a time on a busy machine.

These checks use fictional observations. The offline page has no connection to the server. The operator must end capture on the device and the observer must save the incident. A new download needs to be supplied explicitly. Check the camera indicator, audio route, response procedure and eventual recovery with two adults on the intended hardware. Keep enrollment and migration on hold.

## Confirming the glasses display

During a local lesson, the mock glasses logged an acknowledgement for the final image one millisecond before the display library logged the completed send. The library then timed out after five seconds. The spoken explanation finished, but the app recorded zero confirmed images. The failed test stays part of the record. The two log entries alone cannot tell us what a learner would have seen.

The [display check](../mobile/modules/edulens-glasses/android/src/dual/java/ai/edulens/glasses/CueDelivery.kt) allows one more send of the same final page after a slow rendering failure. The library reports the same code for several errors, so elapsed time limits which failures qualify. The app checks that the display, turn and lesson remain active. A change of question, pause, hide command or cancellation stops the retry. The explanation and the first animation frame never replay. The app credits the cue once, only on a positive acknowledgement.

Eight [delivery tests](../mobile/modules/edulens-glasses/android/src/androidTestDual/java/ai/edulens/glasses/CueDeliveryTest.kt) cover late results, repeat failures and interruptions. The simulated tutor now sends the explanation, image and invitation in the same order as the server. Both paths still have to produce a confirmed cue within the original 18 seconds. Verify the visible page, timing and clearing behavior on the intended glasses before using this with learners.

## Repeatable Android history checks

The [history experiment](ANDROID_HISTORY.md) connects the packaged app check to the device and scale work. In an earlier 1,000-report trial the app showed the confirmed report, then the observer timed out waiting for the newest row. Ten repeats passed. That evidence cannot establish the cause. The observer now waits for a steady, visible button before sending one touch. Nine [observation tests](../mobile/modules/edulens-glasses/android/src/androidTest/java/ai/edulens/glasses/HistoryObservationTest.kt) check moving or clipped controls, window changes, the time limit and the record at a given position. Four [frame counter tests](../mobile/modules/edulens-glasses/android/src/androidTest/java/ai/edulens/glasses/HistoryFramesTest.kt) check that the same process supplied meaningful readings throughout the swipes. Both Android builds run these tests. Including the glasses delivery checks, the companion runs 73 native tests and the phone-only build runs 54.

Use a fresh report path for each [measurement](ANDROID_HISTORY.md#run-and-verify-a-batch). The [history verifier](../scripts/verify_history.py) reads the successful companion job and both original trial files. It recomputes the ranges and counts and requires matching build and emulator settings. Short diagnostics, incomplete trials and different graphics modes cannot produce a verified comparison. These extra measurements stay separate from the six [clean-checkout jobs](#verify-a-clean-checkout).

Scheduled and manual runs of the workflow check the original trials before the companion job can pass. Their separate history artifact keeps the available JSON files on failure. Push and pull request checks run the six jobs without the extra timing experiment. Local reports establish neither a hosted result nor a physical device budget.

## Curriculum in packaged reports

Earlier APKs copied the whole practice directory, including grading answers, unpublished questions and internal review forms. Both Android builds now [generate two report files](../mobile/modules/edulens-glasses/android/build.gradle) from the shared curriculum. Each exercise keeps its permanent ID, display text, skill and retirement flag when present. Each topic keeps its label and suggested activity. Retiring an exercise preserves its entry for old reports. The server still selects and grades practice from the original catalog.

The [APK check](../scripts/practice_assets.py) opens both the app and the Android test package before installation. It compares every field and exercise position against the source in the checkout. It rejects missing IDs, extra fields, duplicated entries, the original practice files and recognizable curriculum copies in other structured assets. Only the test package may carry the matching score fixture. Each Android job reports the two catalog counts, which the matrix checks against the checkout. Those counts alone cannot establish what an arbitrary APK contains.

For a release or a [device rehearsal](UPGRADE_REHEARSAL.md), verify the candidate with its own source. An older installed app can still be inspected and used as the starting point for an update. Replacing an APK does not remove copies of earlier builds from other locations.

## Local paths in Android libraries

A compiler can embed the absolute name of a header in a native library. In both local releases a React Native header exposed the build account’s home directory. The [prebuild plugin](../mobile/plugins/withNativeBuildPaths.js) registers [path mappings](../mobile/plugins/nativeBuildPaths.gradle) before React Native evaluates the app. The compiler can still identify files relative to the mobile project and Gradle cache.

The [native library check](../scripts/android_build_paths.py) reads the shared libraries for every packaged architecture. It rejects recognized private build locations without printing the matched text. Two stock React Native debug libraries include the vendor’s generic Linux root cache location. Only that location in those libraries is allowed. Personal home paths remain disallowed there too. This check covers known source path patterns in native libraries. It cannot establish the absence of all sensitive strings or prove signing identity.

## Independent review and the returning learner

Use freshly generated [curriculum](CURRICULUM_REVIEW.md), [method](METHOD_REVIEW.md) and [safeguarding](SAFETY_REVIEW.md) worksheets from the same candidate. Collect curriculum judgments before sharing the method file. Each browser form contains one blank review and its rubric. It saves locally, checks completeness and opens matching drafts. The version check covers the rubric and how the browser records choices. An independent reviewer still supplies the judgments. Only the separate comparison command runs the tutor. It rejects changed prompts, reordered references, duplicate keys, stale files and incomplete reviews. Its output identifies cases and differences without copying the reviewer ID or written examples. Keep the original private.

The [optional browser exercise](../tests/review_browser.py) uses temporary fictional entries with deliberate disagreements. With Playwright and its browsers already installed in a separate Python environment, run the following from a clean project checkout. Set `BROWSER_PYTHON` to that environment's interpreter. No browser dependency is needed to generate or use the worksheets.

```sh
for engine in chromium firefox webkit; do
  "$BROWSER_PYTHON" tests/review_browser.py --engine "$engine" --python .venv/bin/python || exit 1
done
```

The exercise checks 39 curriculum entries, 83 method entries and 21 safeguarding entries per browser. It checks visible controls, labels and menu sizes on every section at twelve widths. It rejects damaged drafts, saves and reopens partial work, checks the downloaded file against the comparison result and requires deliberate disagreements to stay blocked. The temporary forms are discarded. The engineering baselines and the browser exercise cannot provide independent approval.

The [phone stand](LESSON_EVENTS.md) offers “check what I remember” when earlier work is available. A learner can still start fresh. A completed math hint counts as guided work. A withheld hint earns no such label. A response saved before method grading remains ungraded. If the detailed attempts are empty, the previous summary can guide practice without rewriting the saved record. A flagged report stays out. “Try at home” is an activity for the displayed topic. The lesson selects the actual follow-up from eligible history.

## Packaged practice and the adult return visit

Each Android job requires three fresh installs. After the existing lesson and history checks, the [practice check](../scripts/packaged_practice.py) opens one of two empty records on the [product server](../scripts/rehearsal_server.py). It requests a worked example, accepts the explanation, asks for an independent question, supplies the answer and explains the method. It compares the phone report with the synced result.

The check restarts Android's app process, marks the saved result for review without a key and checks that the correction is pending only on the phone. Reopening with the same key must change just the original flag. A different learner supplies the correct ratio but skips the method. After reopening the app, the learner asks to review that gap, receives guidance and solves a different problem independently. Both reports must remain accessible in order. Both server records must match their prior snapshots after a server restart. The [combined check](../scripts/verify_matrix.py) requires all three lessons, 13 local replies and zero provider calls on each Android build.

The [adult launcher](ADULT_REHEARSAL.md#connect-for-built-in-practice) checks the worksheet, source, six jobs and installed APK before pairing. It can reopen the original private records on a later visit. [Setup tests](../tests/test_rehearsal.py) cover mismatched builds and recorded stops. [Storage tests](../tests/test_rehearsal_workspace.py) and [connection tests](../tests/test_rehearsal_server.py) cover concurrent use, unrelated databases, inherited server settings and interrupted pairing.

A typed fraction calculation exposed a method the tutor could not verify despite a matching answer. The family report now says what the tutor could verify. The [independent method review](METHOD_REVIEW.md) includes eight additional, unlabeled notation examples alongside the 60 engineering references and at least 15 fresh examples. A disagreement in any group blocks the review. The scoring logic remains unchanged pending educator judgment.

Record real visits separately. The camera, speech, live page reading, intended signer, hardware, representative recovery and 72-hour return still need direct evidence. Keep enrollment and production upgrades on hold.

## Fourteenth implementation phase

This phase prepares [supervised adult rehearsals](MASTER_PLAN.md#run-a-supervised-pilot). Both app variants explain the data flow and stop controls before launch. A failed status read clears the prior learner's view and blocks a new launch through a pending retry. The [component tests](../mobile/tests/companion.test.js) hold the retry open and switch the learner before returning a fresh status.

The [packaged Android check](../scripts/packaged_history.py) uses two disposable records with a shared lesson ID and timestamp but different content. It closes each record, checks the empty guest form through the bottom of the screen and returns to the first learner. It compares both records on the server, verifies the export survives deletion of its report and removes that file separately. The matrix requires both app variants to exercise the notice and handoff.

Use the [observer guide](ADULT_REHEARSAL.md) to prepare a private worksheet and check a saved draft. The [decision checks](../tests/test_pilot.py) use synthetic observations and records. They cover missing measurements, a premature return, a stop beside a damaged file, changes during verification and stale lead decisions. The [evidence tests](../tests/test_pilot_evidence.py) exercise the original review forms, device trials, model attempts and upgrade reports. A local build or local practice always leaves learner use on hold.

Keep the physical tasks, elapsed return visit, original independent reviews, distribution signing history, representative recovery, approved live tutor measurements and signed supervision decision open until actually completed. The checker compares bytes and recorded decisions. It cannot identify a signer or observe a camera, operator or device.

## Thirteenth implementation phase

This phase covers the local part of [signed upgrade and recovery](MASTER_PLAN.md#rehearse-the-upgrade-and-rollback). The [rehearsal guide](UPGRADE_REHEARSAL.md) connects an exact read-only comparison of the installed companion to three signed APKs, their clean verification checkouts and the emulator run. A separate [offline checker](../scripts/verify_upgrade.py) rejects mixed builds, missing comparisons and incomplete retries.

The local exercise uses a disposable certificate, synthetic integration settings, temporary version codes 6, 7 and 8, and fictional records. Four offline changes survive the first update. The previous backup must fail comparison before reconciliation. A second correction survives recovery on a higher-code build. Both uploads lose half their replies after commit. Each is retried through two restarts. The [database comparison](../scripts/upgrade_recovery.py) checks the frozen history both before the recovery connection and after both retries. This catches a missing preference receipt or old sync token even when the displayed reports still match.

The normal source remains at code 6. An emulator rehearsal cannot establish the previous distribution history, registration and speech on the intended glasses, or a safe recovery time for real records. Repeat with the actual signed artifacts and obtain independent recovery review. Keep enrollment and migration on hold.

## Twelfth implementation phase

This phase covers [tutor evaluation and cost](MASTER_PLAN.md#evaluate-the-tutor-and-its-cost). The [local rehearsal](MODEL_EVALUATION.md#rehearse-without-a-provider-key) runs the short benchmark and two continuous profiles through the lesson server. The additional profile probes the learner’s reasoning about algebraic fractions, equations and ratios. The provider in this rehearsal is scripted and its token counts are invented.

The [candidate tests](../tests/test_eval_candidate.py) check every attempt’s cost, including partial runs and a failed retry after a successful measurement. They also reject a changed answer key, misplaced review items and bills whose totals mask changes to individual calls. The [loopback tests](../tests/test_eval_rehearsal.py) exercise the evaluator without a provider key and check that a rehearsal cannot qualify a model.

Keep live performance and price estimates open until the account rates, budget, measured replies and independent reviews are available. The six automated jobs use simulated providers. Keep enrollment and production upgrades on hold.

## Eleventh implementation phase

This phase covers [device behavior and scale](MASTER_PLAN.md#measure-device-behavior-and-scale). The phone test checks camera release and reacquisition while the preview surface remains valid. Speech tests exercise an interrupted recognizer, a permission grant arriving during an overlay and cancellation before returning. With the added restored-summary case, the companion expects 52 native executions and the phone-only build expects 41, including repeated suites.

Run the [history experiments](ANDROID_HISTORY.md) on the companion emulator with the same installed instrumentation as the Android job. Compare the fingerprints, counts, retries and swipes for each size. Use the separate [physical comparison](DEVICE_CHECK.md#compare-repeated-trials) for adult observations. Synthetic capture fixtures exercise the comparison rules. They provide no evidence of real microphone, camera or glasses behavior.

## Tenth implementation phase

This phase addresses [lesson architecture](MASTER_PLAN.md#simplify-the-lesson-architecture). It preserves the score formats, record schema and exercise IDs. The [navigation tests](../tests/test_lesson_navigation.py) cover rejected worksheet readings, practice at confirmation and requests for examples during a method check. The [guidance tests](../tests/test_guidance.py) check the four-exchange memory limit, interrupted turns and misplaced acknowledgements.

The [connection tests](../tests/api/test_delivery_boundaries.py) hold the provider open during cancellation. Both phone and glasses must receive a local pause while it closes. Only the latest waiting replacement can start another request. Phone acknowledgements remain valid when the display updates before the server finishes sending. A failed send leaves no pending context.

The [Android delivery checks](LESSON_EVENTS.md#display-and-speech) distinguish visible text from completed playback. Both builds replay the same eight score traces. The companion runs 48 native test executions and the phone-only rehearsal runs 37, including deliberate repetitions. Require [all six local jobs](#verify-a-clean-checkout) on the same candidate. Repeat the three independent reviews with new worksheets. Real audio routing, capture shutdown and interruption latency still require physical trials.

## Ninth implementation phase

Keep the pilot and record migration on hold. This phase covers [repeat practice](MASTER_PLAN.md#build-credible-practice-and-review) and the family report. The live catalog still contains 15 questions. An educator can review the two proposals without making them available in a lesson.

The [lesson tests](../tests/test_review_continuity.py) exercise gaps in several skills, worksheet changes during an explanation and a later correct answer replacing an outdated review. The [selector tests](../tests/test_practice_equivalence.py) cover equivalent forms and distinct questions. A follow-up now records whether its form is similar or different. The report shows this separately from elapsed days and the actual answer and method judgments. Older reports with no comparison stay unlabeled.

The [five-skill journey](../tests/api/test_method_journey.py) tests both generations of score packets through record restore and a family correction. The [shared disconnect trace](LESSON_EVENTS.md) checks early receipt in Android. The [journal tests](../mobile/modules/edulens-glasses/android/src/androidTest/java/ai/edulens/glasses/LearningRecordTest.kt) use 2,500 fictional reports to check whether repeated practice can hide an old gap. They change a flag, remove a report and replace a report body after the first lookup. The [packaged rehearsal](../scripts/packaged_history.py) checks that the two same-time reports show distinct follow-up descriptions and that an exported correction retains its original evidence.

Use the [clean checkout procedure](#verify-a-clean-checkout) for all six local jobs. Run `.venv/bin/python scripts/review_curriculum.py baseline` alongside the method and safeguarding examples below. Generate fresh, separate blank packets for all three reviews. Ask the educator to submit the [curriculum worksheet](CURRICULUM_REVIEW.md) before seeing the numerical answers in the method worksheet. A match against engineering examples cannot establish independent agreement, learning gains or physical device performance.

## Eighth implementation phase

**Hold for independent review and device trials.** The server now recognizes additional reports of bullying and an unsafe home. It withholds requests for personal details, credentials, learner keys and images of other people. It checks a spoken question with individual lines of a cue, including a title read before the spoken words. English phrase matching still has limits. Use the [blind safeguarding review](SAFETY_REVIEW.md#prepare-a-blind-review) alongside physical recognition and capture checks.

The [pause tests](../tests/api/test_guidance_privacy.py) deliberately hold a camera frame in a worker until the page reader has paused tutoring. Both phone JPEG and glasses video buffers must stay empty. A subsequent question must receive the local pause response.

The [grading cases](../tests/test_method_consistency.py) check both orders of multiplication for fractions, ratios and algebraic fractions. The grader checks that each calculation uses an original quantity. A repeated term, wrong units, an unfinished calculation or a contradiction cannot establish a valid method. An explanation can be corrected while the original numerical result stays intact. Run the [educator comparison](METHOD_REVIEW.md) with new labels after grading changes.

The [evaluation checker](MODEL_EVALUATION.md#review-and-qualify-offline) now requires complete, successful server operation counts. The simulated 18-of-20 case passes with two valid but inaccurate readbacks and fails with two malformed responses. Old results missing these counts cannot qualify. Live quality and cost remain unmeasured.

Use the [clean checkout procedure](#verify-a-clean-checkout) and the two local engineering commands below. Keep blank worksheets separate from the answers.

```sh
.venv/bin/python scripts/review_methods.py baseline
.venv/bin/python scripts/review_safety.py baseline
```

## Seventh implementation phase

**Hold for physical trials and review.** Local runs keep their own identity. The [workflow](../.github/workflows/verify.yml) now requires the two Android jobs and all four fast jobs to finish successfully before checking the reports together. This includes scheduled history checks when they run. Use the final `verification` job to assess the whole workflow. An individual report only covers its own command.

### Verify a clean checkout

Use a clean Git checkout for each Android mode. Keep artifacts outside the checkout. Install the constrained dependencies and use the [mode-specific prebuild](../mobile/README.md#phone-only-rehearsal). Run the following in one shell. Keep the same run number and output directory across all six jobs. Set the Python paths to environments installed from this checkout.

```sh
set -eu
export EDULENS_LOCAL_RUN="$(date +%s)"
work="$(mktemp -d)"
mkdir "$work/jobs"
for version in 3.11 3.12; do
  for model in gpt-realtime-2.1 gpt-realtime-2.1-mini; do
    slot="$work/jobs/fast-$version-$model-1"
    mkdir "$slot"
    EDULENS_REALTIME_MODEL="$model" make test-gate PYTHON="python$version" REPORT="$slot/fast.json"
  done
done
```

Use a fresh English-language Android 15 emulator for each job, with `ANDROID_SERIAL` set. Run these commands from the companion and phone-only checkouts respectively. Both builds must target the same architecture. The final command may run from either clean checkout.

```sh
mkdir "$work/jobs/android-companion-1" "$work/jobs/android-phone-1"
make android-gate REPORT="$work/jobs/android-companion-1/android.json"
make -C "$PHONE_CHECKOUT" android-phone-checks REPORT="$work/jobs/android-phone-1/android.json"
.venv/bin/python -m scripts.verify_matrix "$work/jobs" --report "$work/matrix.json"
```

The [report checker](../scripts/verify_matrix.py) binds the six results to one revision, run, attempt and set of dependency fingerprints. The current minimum is 2,713 Python tests and 43 companion tests in two suites per job. Counts must match across jobs. The checker rejects incomplete jobs, reused Android binaries, the wrong package, missing suites and mismatched application versions. A typed lesson with speech unavailable is recorded separately from an observed microphone denial and retry. A passing matrix covers automated checks only.

On a fresh Linux x86-64 container the first React Native test took 13.3 seconds. Jest's default five-second limit stopped it before the suite could pass. The companion screen suite allows 30 seconds per case because any isolated case can incur the first render. Requests in these tests still resolve explicitly. A startup regression now checks that an old reply arriving after a learner change cannot replace the current report or redirect its export.

GitHub Actions records its own revision, run number and attempt. After a failure rerun **all jobs** so that old reports cannot fill gaps in a newer attempt. Ordinary local development checks can run without Git or a run number. Their reports cannot complete a candidate matrix. Keep the reports with the matching source and verify their origin separately. The reports have no digital signature.

The [read-only Android check](UPGRADE_REHEARSAL.md#inspect-an-installed-companion-before-choosing-a-version-code) compares codes for the selected user. Check the actual production installs and signing history before changing the version. The [larger restore](RECORD_SYNC.md#measure-a-larger-synthetic-restore) exercises 12,500 synthetic reports, including committed edits retried from an older cursor. Obtain a separate comparison using representative recovery data.

## Sixth implementation phase

**Hold for independent review and physical trials.** This phase addresses lesson interruptions, large record restores, interrupted recovery and repeatable Android verification. The release version in the working tree remains 1.4.0, code 6. All model responses and learner records used in these checks were synthetic.

### What changed

An interruption that arrived with a camera frame could let a canceled question reach the reader on Python 3.11. The [lesson handler](../src/api/glasses.py) now tracks the frame request, delivery and outcome together. Canceling a buffered turn counts once even if its reply never started. A provider returning a late result or error during cancellation cannot update the page, speak a stale answer or turn a timeout into a success. Explicitly switching worksheets while the first read is pending requires a fresh view. Rephrasing can use the existing view. The [regression cases](../tests/api/test_lesson_interruptions.py) compare the actual image dimensions and exercise a previously buffered glasses frame.

The record endpoint now encodes report data once. For 2,500 reports on this Mac, median time to receive the full response over loopback fell from 55.74 to 15.58 ms. The bodies matched byte for byte in all 72 timed requests across three history sizes. Both sync formats passed 30 trials in total with overlapping reads and writes. Every trial checked that the writer actually waited for the held lock. Six forced timeouts left their cursors unchanged. These are [server measurements](HISTORY_BENCHMARK.md#sixth-phase-response-encoding). Phone rendering, power and heat remain unmeasured.

The [backup checker](RECORD_SYNC.md#check-a-frozen-backup-before-startup) can compare an offline file with a previously recorded SHA-256. The recovery exercise terminated a child process inside an unfinished reconciliation transaction and verified the pre-crash state on reopening. It also dropped the acknowledgement of a later upload. Two reconnects per synthetic learner left four confirmed reports, no pending writes and one uncertain copy for human review. The small fixture took 8.83 ms to restore and 9.22 ms to reconcile and verify in one run. A representative backup still needs an independent comparison.

### Android networking and upgrade

The companion and its test server moved together from OkHttp 4.12.0 to 5.4.0. The Android library metadata for 5.5.0 and 5.5.1 requires compile SDK 37. The project uses SDK 36. Gradle resolved 5.4.0 for both builds. Both native lint reports showed zero errors and zero warnings. The check now rejects the formerly accepted dependency warning too. Third-party Gradle and Expo build messages are separate from the native module lint result.

The Android 15 ARM64 emulator passed 42 instrumented executions for the companion, including both wearable test setups, and 31 for the phone rehearsal. Each mode passed the packaged phone lesson, permission denial and retry, rotation, backgrounding, guest report replacement, same-time history selection, export and deletion checks. These counts include deliberately repeated suites. They do not count unrelated reruns as new coverage.

An in-place upgrade used the saved Phase 5 source and a Phase 6 candidate. Both used the same disposable key and fictional Meta values. Code 7 was set only inside the isolated candidate copy. The verifier checked the signer, versions, packaged settings and manifest. The [upgrade rehearsal](UPGRADE_REHEARSAL.md) preserved four offline edits after the server committed them and the connection dropped before acknowledgement. Two reconnects left the same confirmed records and versions.

| Tested ARM64 artifact | APK SHA-256 |
| --- | --- |
| Previous companion, temporary signer, code 6 | `248c4ae53707a43c9a3b8d951d5ab9435b12fae140ba490921a92b2cf381600e` |
| Upgrade candidate, temporary signer, code 7 | `1b3d1bab7b9740a63339027049a001d92da696f2c94f1d578aa33ec34c7e7ffb` |
| Local companion, code 6 | `45d2c41a07f096f55e9d38c7d985a8e2531fcf9991cd18abb848a1a128190614` |
| Local phone rehearsal, code 6 | `a5b9e5990d1ba5dccbbba63b79d4fc3ac727c293c10c5327d3b5eef60ad27d07` |

The upgrade pair predates the last Kotlin cleanup. The local companion removes a deprecated string index operation in glasses tutor-name recognition. Its native checks include a name-only utterance. The phone build excludes this code. Repeat the upgrade on the exact release pair after the production version and signer are known.

### Reproducing the sixth phase checks

Install the constrained Python and locked mobile dependencies as described in the [setup guide](../README.md#local-setup). Run the following from the repository root. Use a new output path for each run. Repeat the fast checks under both Python 3.11 and 3.12.

```sh
EDULENS_REALTIME_MODEL=gpt-realtime-2.1 make test-gate REPORT=fast-standard.json
EDULENS_REALTIME_MODEL=gpt-realtime-2.1-mini make test-gate REPORT=fast-mini.json
.venv/bin/python scripts/rehearse_recovery.py
```

For each Android mode use its [own prebuild](../mobile/README.md#phone-only-rehearsal) and a fresh English-language emulator. Run `ANDROID_SERIAL=emulator-5554 make android-gate REPORT=companion.json` for the ordinary build or `ANDROID_SERIAL=emulator-5554 make android-phone-checks REPORT=phone.json` for the rehearsal. To check an already built pair of APKs in the same checkout use `.venv/bin/python -m scripts.verify_android --skip-build --report existing.json`, adding `--phone-only` for that mode. Set the emulator serial first. This last form records that it reused artifacts.

The fast command checks individual pytest and Jest cases against the reported totals. It rejects empty reports, duplicate cases, skipped tests, incomplete totals and Jest retries. A single deliberately skipped Python test in a disposable copy produced a failed summary at `verify-counts` despite successful test runner exits. These checks cover the tests collected by each runner.

The Android command checks every expected native suite, both APK hashes, the installed bytes, version alignment and dependency inputs. It checks the packaged app before and after each exercise. A failed summary identifies the last stage. Raw test reports stay in temporary storage. Only the compact JSON goes into the [workflow artifacts](../.github/workflows/verify.yml). The longer history checks keep separate [measurement files](ANDROID_HISTORY.md#run-and-verify-a-batch).

Python 3.11.15 and 3.12.13 each passed 1,183 tests under both simulated model settings. Each run passed Ruff, TypeScript and 25 companion tests. The separate 32-case audit passed. One upstream Starlette test-client deprecation warning remains. Workflow syntax was checked locally. A hosted run, real hardware trials, live model cost and quality evaluation, independent grading and safeguarding reviews, a production-signed upgrade, representative recovery and supervised adult visits remain open. See the [release decision](MASTER_PLAN.md#release-decision-record).

## Fifth implementation phase

**Hold for hardware trials and independent review.** This phase implements the phone-only rehearsal option from [P1](MASTER_PLAN.md#measure-device-behavior-and-scale). The usual companion still supports both lesson modes. The separate app is for adults and fictional pages. A narrower pilot still requires an explicit decision.

### Separating the two Android builds

The [local rehearsal](../mobile/README.md#phone-only-rehearsal) has its own app identity, link scheme and private storage. It omits the Meta SDK, glasses capture service and wearable settings. The phone interface waits for Android to identify the build before offering controls. Restored reports keep their original source labels. Using the same learner key would still connect both apps to the same server record.

The rehearsal failed closed when asked to sign for distribution, override its build mode, keep the original app link or retain a Meta resource. Package checks examine the merged manifest, permissions, resources, compiled classes and known wearable libraries. Only camera, microphone and internet permissions from Android were present in the phone APK. The companion verifier rejected that APK, and the phone check rejected the test-signed companion.

The [physical phone check](DEVICE_CHECK.md) verifies the local file, checks installed bytes and version at each end of the observation, and reports changes in rendering, app memory, battery level and temperature. It requires a named USB phone with one Android user. The rehearsal report explicitly omits a distribution certificate. The operator records the task, audio route and visible capture behavior separately. Tests used simulated diagnostics. The device command refused the emulator. Reading selected Android fields separately on the emulator checked their format only.

### Fifth phase local evidence

Python 3.11.15 and 3.12.13 passed 1,088 tests each under both simulated model settings. Ruff, TypeScript and all 25 companion tests passed in each run. The original 32 audit cases also passed. The existing Starlette test-client deprecation warning remains. Workflow syntax passed locally. The [workflow](../.github/workflows/verify.yml) now builds and exercises both configurations in separate jobs. A hosted run remains open.

Both local ARM64 builds came from independent Expo prebuilds. Android 15 emulator instrumentation passed 31 executions for the phone app and 42 for the companion. The first includes three tests for retained pairing settings, wearable calls and component availability. The second includes seven wearable cases run twice. Both ran speech, report, scoring, save and restore, phone stand and interrupted lesson checks. Both offline native lint reports showed zero errors and zero warnings. The network dependency remains pinned. An offline lint result cannot establish that its earlier upgrade warning has been resolved.

Both installed apps passed camera denial and retry, microphone denial and retry, rotation with an unsent draft, a typed lesson, return from the background and guest report replacement. Each also restored same-time lessons, flagged and exported the selected report, canceled one deletion and confirmed the next. The server retained the other report.

One companion test exceeded five seconds during a concurrent build. The complete matrix and a separate run with the Jest cache disabled passed using the original timeout. A second prebuild removed the first temporary APK during a history run. The results below use rebuilt packages, with no intervening prebuild during testing.

| Android 1.4.0, code 6 | APK SHA-256 |
| --- | --- |
| Local phone rehearsal | `ce504ab616d24f5114d0db67bddcfc9ae1c5a66cdddf4c4bde7578b264b4259e` |
| Local companion | `f212290e65e3acda69bd2242f71ab25f02b0cb213425c83f6e5d1f07d56d4422` |
| Companion with synthetic Meta settings and a temporary signing key | `6db198cb0d146312e2cec053a56dd9bb941298e81c52016aa3601ef302cb3783` |

The third APK passed signature, version, resource and manifest verification locally. No production key or live integration was involved. Keep existing records and pilot enrollment on hold pending the [outstanding qualification work](MASTER_PLAN.md#work-remaining-after-local-implementation), including independent educator and safeguarding review, approved paid measurements, real phone and glasses trials, a production-signed upgrade, representative backup recovery and supervised visits.

## Fourth implementation phase

**Hold for independent review and device qualification.** This phase addresses the remaining local work on grading, safeguarding and upgrade preparation. No live model, real learner database, production certificate or physical device was used. No new exercise ID was activated.

### What changed for learners and reviewers

The local grader accepts unit-rate solutions on the map and mixture questions, typed inverse calculations and distance abbreviations. It checks signed conclusions, stated units, arithmetic and fraction or ratio equalities before crediting an explanation. A correct numerical answer is retained while the learner clarifies a method. This covers the current English questions and tested paraphrases. The grammar can still miss an unfamiliar explanation.

The [educator worksheet](METHOD_REVIEW.md) presents the 15 questions and 60 fictional explanations without the engineering labels. It requires separate, unseen examples and binds results to the candidate. All 60 existing engineering cases matched. A blank form was refused. Five [lesson and record tests](../tests/api/test_method_journey.py) follow all five skills through scoring, SQLite restore, a family correction and a later practice choice. The Python tests model the phone’s construction of the next lesson history. They do not exercise Android playback.

The [safeguarding exercises](SAFETY_REVIEW.md) add disclosures about going home, being followed or being mocked at school, with nearby ordinary classroom phrases. Synthetic phone and glasses sessions withheld identifying requests, including one split across speech and a visual cue. A request to write a name on a worksheet is blocked when that worksheet is on camera. Independent review of both the language and the support response is still needed.

### Upgrade and recovery checks

An unversioned table with permanent lesson IDs previously passed as a timestamp-keyed layout. Startup could replace those IDs during migration. Startup now recognizes the released layouts before replacing tables. In the regression cases the rejected files remained byte-for-byte intact.

The [backup checker](RECORD_SYNC.md#check-a-frozen-backup-before-startup) opened a read-only synthetic snapshot of two learners, migrated a scratch copy twice, and verified 2,504 reports, 360 flags, two deletion markers, two profiles and two sync cursors. It accepted a matching restored copy and rejected a second file with missing flags. The separate [recovery rehearsal](../scripts/rehearse_recovery.py) rejected a stale backup and verified four confirmed lessons, zero pending writes and one uncertain copy held for review after two reconnects. It now compares the frozen and reconciled SQLite contents before reconnecting either phone.

The [distribution verifier](../scripts/verify_android_signer.py) checks the signed APK against the source version, application ID and manifest. With Android Build Tools 37.0.0, resource-only fixtures signed with a throwaway key accepted the synthetic 5-to-6 upgrade. The verifier rejected an unrelated app ID, mismatched version, debuggable build, enabled backup, incorrect glasses resource link and repeat version. These fixtures exercise the verifier only. The earlier emulator upgrade remains documented below.

### Fourth phase local evidence

Python 3.11.15 and 3.12.13 each passed 1,001 tests under both simulated model settings. Each run also passed Ruff, TypeScript and 17 companion tests. The 32 original audit cases passed separately. The existing Starlette test-client deprecation warning remains. Workflow syntax and whitespace checks passed locally. No hosted run was started.

A clean Android ARM64 release build of the actual companion passed the new signer, manifest, integration and version checks using synthetic values and a temporary key. The rehearsal APK was 1.4.0, code 6, SHA-256 `0bb7d869368a772a672995fbfcfef22e3441822c61c4f05aea5d0326e7c6628d`. Android module lint found zero errors and one warning for the pinned network dependency. The Android app source was unchanged. This phase did not rerun the phase-three emulator suite or install anything on hardware.

The remaining decisions require independent math and safeguarding review, approved live tutor measurements, physical phone and glasses trials, a higher unused distribution code, verification with the intended signer and integration, independently checked recovery on a representative backup and an [adult rehearsal](ADULT_REHEARSAL.md). Keep the pilot and existing learner records on hold.

## Third implementation phase

The current release decision remains **hold**. All work in this phase used temporary test records, a disposable signer and synthetic model responses. The [adult rehearsal and release record](ADULT_REHEARSAL.md) identifies the decisions still needed before involving learners.

### Changes since the second phase

For a single offline save into an already indexed history, the Android journal inserts the report at its sorted position and retains the old list for any reader still using it. Sync snapshots the queued IDs and their operation versions together. An acknowledgement can remove only the write it confirms. A retry of the same lesson retains a pending family correction. A different body colliding with a previously confirmed report cannot inherit its flag. Full restores and ambiguous changes still rebuild the index. The on-disk format and checked commits are unchanged.

The companion's **Lesson controls and privacy** section appears before the launch controls. It distinguishes guest reports from synced records and explains how to stop capture, report a mistake and handle exported files. The [history experiment](ANDROID_HISTORY.md) now separates the time spent in storage, indexing and sync. The [upgrade rehearsal](UPGRADE_REHEARSAL.md) exercises four offline edits and an interrupted upload.

The [model evaluation runner](MODEL_EVALUATION.md) uses one budget for all three workloads and saves the known spend when evidence is incomplete. It checks fixture paths and configured model rates before starting, stops on missing usage, and requires two completed human reviews tied to the same measured candidate. A passing offline test of this runner gives no live quality or cost result.

### Local checks and limitations

Both simulated model settings passed on Python 3.11.15 and 3.12.13. Each of the four configurations passed 837 Python tests, 17 companion tests, TypeScript and Ruff. The separate original audit passed 32 of 32. The Starlette test-client warning remains. The offline qualifier rejected a directory with no measurements. Regression tests reject zero-priced receipts even when all the totals agree. The SQLite rehearsal compared two migration starts, refused a stale backup and reconciled four confirmed reports, zero pending writes and one copy awaiting review.

The API 35 ARM64 emulator passed 42 native executions, including nine record cases in each of two passes. The new case checks sorted history, a reader holding the older list and a delayed acknowledgement of an earlier save. The same-ID correction test also forces a full restore. Lint reported zero errors and one warning for the pinned network library. The journal time measurement now wraps the checked synchronous commit, and lint no longer suggests a convenience call that would lose the result. No warning was suppressed. The check now allows only the existing dependency warning.

Nine [native history trials](ANDROID_HISTORY.md#android-journal) passed with 100, 1,000 and 2,500 reports. All 18 deliberately interrupted syncs recovered. No one-report addition required a full history rebuild. The separate [server trial](ANDROID_HISTORY.md#server-and-database) verified that a locked database refused a write and accepted the retry. Each completed server trial passed the integrity check.

The host experienced severe memory contention. Some Android commands timed out or failed to start instrumentation. For local reruns, a temporary runner extended the wait for Android SDK commands and UI controls. It left measurement boundaries, correctness checks, app network timeouts and repository defaults unchanged. The package tests now check the masked length of a synthetic key before submitting it, after the emulator inserted an extra character during a reconnect. The upgrade test opens a numbered lesson and verifies its device and duration on the report. Rows with distinct timestamps omit those details.

The rehearsal APK was built with synthetic integration values and a temporary key. Its SHA-256 was `2ec43d2ca58cbe9fd3fedf7e0242a78615d4b27ccfa10a203fc708dfc75ad18d`. The previous build was rebuilt with the same temporary key from the phase-two snapshot. Its SHA-256 was `4077abd7c3adb717827fe1ce29c052722285b802ae25b831dd5ae4fca26f8dc6`. Version code 7 applied only to the temporary candidate directory. Source remains at code 6.

The [in-place upgrade](UPGRADE_REHEARSAL.md) passed with those two binaries. The previous build queued a typed phone lesson, a correction on an older phone lesson, deletion of a glasses report and a preference change. The candidate retained all four edits. The server committed the upload, then the proxy cut its response. After restart the phone still showed four pending edits. Two reconnects, each following a restart, produced the same confirmed snapshot and version tokens. The saved report matched the pre-upgrade export, the correction stayed on its intended lesson, the deletion persisted and the preference changed once. The app never acquired microphone permission.

On fresh candidate installs, the packaged phone and history checks passed. At 140% text size the phone showed the data-use notice, handled camera denial and retry, kept typing available through two microphone denials, preserved a draft across rotation and continued sending new camera frames in both orientations. Backgrounding the second lesson replaced the old guest report. Two reports with identical start times could be distinguished, and marking, exporting, cancelling a deletion and confirming it affected only the selected report. The other report remained available.

## Second implementation phase

The active worksheet now keeps its topic, expression and revision together. The independent check decides how to grade each turn separately from composing the reply. Returning to a fraction review after a ratio example no longer crashes on replay. Returning after another fraction example or a new page also restores the expression being reviewed. The [transition guide](LESSON_FLOW.md) and [shared event cases](LESSON_EVENTS.md) cover the expected behavior. The event format is unchanged.

The Android phone lesson now adapts to rotation and window size, with a scrollable panel for larger text and a draft that survives rotation. The phone asks for microphone permission only when requesting speech. A typed submission or the end of a lesson invalidates callbacks from the old recognizer. If an earlier reply arrives while the microphone is in use, the app shows it silently. The companion offers another camera request after a denial and links to app settings if Android has blocked prompts. Closing lesson history requests accessibility focus on the opening control for the same learner.

The server now sends the first scored packet before reading a queued cancellation, replacement question or end request. A real disconnect before delivery can still lose the packet. The server and native listener exercise the same five versioned traces. Six additional server cases cover immediate interruptions after scoring an answer or an explanation.

The [native history experiment](ANDROID_HISTORY.md) checks the device journal across two interrupted responses and a process restart. The [packaged upgrade rehearsal](UPGRADE_REHEARSAL.md) checks continuity of an offline correction when installing a newer signed build over the prior app. Both use temporary records.

### Second phase local evidence

Each combination of Python 3.11.15 or 3.12.13 and the two documented model settings passed 766 Python tests, 16 component tests, TypeScript and Ruff. The models were simulated. The original audit passed 32 of 32 separately. The existing Starlette test-client deprecation warning remains. The first render in an earlier run exceeded five seconds under heavy load. All four final runs passed with the same deadlines. The initial lesson refactor matched 4,680 observations across 630 synthetic sessions. Targeted tests also covered the worksheet and queued-interruption cases above.

The rehearsal used an API 35 ARM64 emulator with two cores, 2 GiB of RAM and an emulated rear camera. A cold boot during a busy build produced Android system timeouts. Subsequent runs used 720 × 1,600 at 280 dpi, preserving the original logical window size, with system animations disabled. The release build used synthetic integration settings and a temporary certificate. Only the disposable build directory used version code 7. The project still specifies 6. The candidate APK SHA-256 was `f7f389ea9ba73b79b9d598c9797aac1e25d609c52022671ad3e390273c246c07`.

Android module lint reported zero errors and two warnings. The orientation warning is resolved. The remaining journal and networking warnings have the same owners and rationale as in the [first phase](#first-phase-android-lint-warnings). The automated check now rejects any return of the orientation warning.

All 40 native executions passed. The previous 33 are joined by six speech cases and a contract test that replays all five shared traces. The packaged phone check passed at 140% font scale. It verified the disclosure, camera denial and retry, both microphone denials, draft retention, newly decoded frames after both rotations, the lesson totals and a second lesson ending on backgrounding. The runner now recognizes the Android resource names used by the Google permission controller.

The separate history check passed same-time selection, flagging, export and both deletion choices. During an earlier run the emulator connection failed while the runner queried the keyboard. The installed APK digest matched the candidate before removal. The runner now filters keyboard status on the device and prioritizes the manager's active state. The test passed on a fresh installation.

The temporary signer verified an upgrade from the previous phase's rebuilt code 6 APK (SHA-256 `c615a8c9b76ce57b5c75491a1ca03cdc1ed5e7bc040d593a58012e854698b5c1`) to the candidate. Both clients already use record format 4. A correction made offline to one of two legacy reports survived the upgrade. Two reconnects, separated by a restart, left two original reports, exactly one flag and no pending correction. The separate [nine native history trials](ANDROID_HISTORY.md#second-phase-on-12-december-2026) recovered from 18 intentionally interrupted sync responses.

### Remaining qualification work

Keep the release on hold. Exercise the supported hardware with TalkBack, real microphone input, playback, camera alignment and actual glasses. Measure time to the visible report, scrolling, storage costs, battery and heat. Run the paid tutor workloads within an agreed budget and obtain independent grading and safeguarding reviews. Repeat the upgrade with the intended production signer and deployment credentials, including offline saves, deletions and preferences. Rehearse recovery on a representative copy and review the supervision plan before any learner pilot. The hosted workflow has yet to run against this working tree.

## First implementation phase

This table records the starting point for the second phase. Its open items describe the state at that time.

| Plan | Current behavior | Evidence and remaining decision |
| --- | --- | --- |
| B0, C1 | The original 32 audit cases have maintained counterparts. The fast gate runs Python, Ruff, TypeScript and React Native component tests. The [workflow](../.github/workflows/verify.yml) runs both model settings on Python 3.11 and 3.12, plus a separate Android emulator job. | [Audit coverage](AUDIT_COVERAGE.md). The local matrix and workflow syntax passed. A hosted run needs the changes pushed to GitHub. |
| S1 | Bullying and current-assessment disclosures pause locally before guidance or scoring. A guided answer is screened as a whole, including speech and lens text, before delivery. Ordinary math language has paired regression cases. | [Safety tests](../tests/safety/test_content_safety.py) and [connection tests](../tests/api/test_glasses.py). New phrases can still be missed. Review the language with a safeguarding specialist and measure the effect of buffering on actual playback. |
| H1 | Opening a report hides prior actions until the lookup succeeds. Missing or failed lookups offer recovery. A session handle and a version of the displayed contents protect flag, delete and export, including a file picker returning after a restore. | [Screen tests](../mobile/tests/companion.test.js), [native version check](../mobile/modules/edulens-glasses/android/src/androidTest/java/ai/edulens/glasses/DisplayedReportTest.kt) and [packaged history](../scripts/packaged_history.py). Complete TalkBack focus, font scaling and simultaneous device changes on hardware. |
| R1, R2 | Format 4 protects offline reports against ambiguous deletions in both directions. The phone keeps uncertain copies out of practice and lets the family preserve a separate lesson or discard only the held copy. A legacy deletion needs proof of the exact confirmed report. | [Record contract and recovery](RECORD_SYNC.md). Upgrade the server first. Repeat process death, restore and two-device checks on the actual candidate before migrating any records. |
| G1, G2 | Answer and method are evaluated separately. The practice selector distinguishes a new form from another instance of the same exercise. IDs 0–14 remain stable. Two proposed questions are staged outside the live catalog. | [Method corpus](../tests/fixtures/methods_v1.json) covers four explanation classes per question. Obtain independent educator labels, a held-out set and a compatibility decision before activating more questions. |
| A1 | The initial review choice is a pure decision with an injectable clock. Pending review stays separate from the active worksheet. | [Lesson transitions](LESSON_FLOW.md) and [characterization tests](../tests/test_lesson_flow.py). Cross-language event fixtures and the remaining flow extractions are still open. |
| C2 | The runner checks class and test identities, start and finish pairs, errors, skipped runs, both lint reports and both APKs. Packaged checks install only on a fresh emulator. | [Runner failure tests](../tests/test_android_checks.py). Camera denial and retry, speech availability and interruption, rotation, and accessibility still need additional coverage. |
| P1 | Timed restore, unchanged sync and one flag at 100, 1,000 and 2,500 reports. Each trial verifies identity and retry after a lost acknowledgement. | [Server measurements](HISTORY_BENCHMARK.md). Measure first usable report, memory, scrolling, camera, heat, battery and playback on supported phones and glasses. |
| M1 | The 20-page workload and two continuous profiles record comparable conditions, partial spend and budget stops. Review is tied to the measured output. | [Evaluation guide](MODEL_EVALUATION.md). No paid evaluation was run. Live cost, latency, readback quality and human review remain open. |
| D1, E1 | Three-build rehearsal, synthetic recovery and an [offline adult worksheet](ADULT_REHEARSAL.md) tied to the verified candidate. | [Signing guide](../README.md#android-distribution-signing). Select a higher unused version after checking installed versions. Verify production identity, real integration, signed in-place upgrade, independent recovery, adult observations and supervision before inviting learners. |

## Reproduce the checks

Install the [development dependencies](../README.md#local-setup) and run from the repository root. The normal tests use synthetic data and provider doubles. No model key, external record path or learner key is needed.

```sh
EDULENS_REALTIME_MODEL=gpt-realtime-2.1 make test-gate
EDULENS_REALTIME_MODEL=gpt-realtime-2.1-mini make test-gate
.venv/bin/python scripts/rehearse_recovery.py
.venv/bin/python scripts/measure_history.py --repeats 5
```

For Android, use a clean checkout, Node 22, the Android SDK, Java 21 and a fresh English-language API 35 emulator with an emulated rear camera. Set the serial to the exact disposable emulator. The instrumentation runner clears the library test package. The packaged checks refuse any existing companion installation or retained app data. The export test expects the default Downloads location.

```sh
(cd mobile && npm ci && npx expo prebuild --platform android --no-install)
ANDROID_SERIAL=emulator-5554 make android-checks
ANDROID_SERIAL=emulator-5554 make packaged-check
ANDROID_SERIAL=emulator-5554 make android-history
```

For the separate upgrade check, use [two APKs signed with the same key](UPGRADE_REHEARSAL.md). The nightly and manual workflow runs include the history experiment. A normal pull request runs the native and packaged checks without the longer history trials.

## First phase local evidence

The starting snapshot passed 419 Python tests. The new matrix passed 700 Python tests and 13 component tests in each of the four Python and model combinations. TypeScript, Ruff, whitespace and workflow syntax passed. The original external suite passed 32 of 32 separately. The Python suite reports one upstream Starlette test-client deprecation warning.

The Android API 35 ARM64 emulator passed 33 instrumented executions. Seven wearable cases ran against each of two connection setups. Eight record cases ran in both save and restore passes. Three further cases covered a changed report identity, the phone stand and an interrupted phone lesson. The release APK was built from a clean Expo prebuild and rebuilt after the last native changes. A synthetic integration and a disposable signer exercised distribution checks. Missing and mismatched integration settings and a wrong expected certificate were rejected. No production credentials were used.

An earlier repeat during heavy host load timed out in the first React Native render and a mock wearable turn. Both subsequently passed without increasing test deadlines. The Android checks now identify the failed class and case without echoing the instrumentation payload. Monitor timing on the first hosted runs.

Both packaged checks passed on the final APK. The phone journey verified the disclosure, typed practice, saved report and denied microphone. The history journey restored same-time lessons, flagged only the selected one, compared the exported JSON, cancelled a deletion and confirmed the intended deletion. One repeat of the phone journey stopped during an Android automation operation and left the disposable test package installed. Its APK hash was checked before removing that installation. The same APK passed on a fresh install. The cause of that interruption is unconfirmed.

The final rehearsal APK SHA-256 was `0529915a8a03a00e3dfe0a9eea06f77fcf99a30aee096e372ca9ca4d24495ca6`. The build also rejected verification against a different expected signing certificate. The temporary key is unsuitable for any subsequent upgrade.

The recovery rehearsal compared two migration starts, rejected an obsolete restore, reconciled later saves and deletions, and reconnected two synthetic learner journals twice each. Four reports were confirmed, no pending writes remained and one held copy remained available for family review. The rehearsal assumes an intact frozen database from the same branch.

## First phase Android lint warnings

The native module went from 28 warnings to three with zero errors. The runner compares text and XML results and rejects increases outside the reviewed groups. The lint configuration has no new suppressions.

| Owner | Count | Reason to keep this behavior and when to revisit |
| --- | ---: | --- |
| Records | 1 | The shared journal helper checks the synchronous commit result for migration, recovery, conflict handling, deletion, preference edits and restore. The suggested convenience API discards that result. Revisit with a persistence change that preserves error reporting and restart safety. |
| Android camera | 1 | The phone stand still requests portrait orientation. Test rotation, resizing, camera release and preview geometry together before removing the fixed orientation. |
| Android networking | 1 | OkHttp 4.12 remains pinned with its matching mock server. Evaluate the major upgrade separately against both camera transports, cancellation, interrupted sync and restore. |
