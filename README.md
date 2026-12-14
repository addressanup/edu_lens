# EduLens

EduLens is a local Android homework tutor. The companion sends recent worksheet views and spoken questions over a paired loopback connection. The server handles practice checks locally and uses OpenAI Realtime for page reading and guided questions.

Use an adult operator, a second adult observer and fictional worksheets. Keep learner enrollment and record migration on hold. The [development plan](docs/MASTER_PLAN.md) records the original baseline. [Implementation and verification](docs/VERIFICATION.md) tracks the current checks and what still needs a device or independent review.

Prepare an [offline observer worksheet](docs/ADULT_REHEARSAL.md#prepare-one-worksheet) for the exact APK and setup. For built-in practice, [start and resume two private test records](docs/ADULT_REHEARSAL.md#connect-for-built-in-practice) on the verified app. Check data use, stopping capture, corrections, switching records and a real return after 72 hours. The [tutor evaluation guide](docs/MODEL_EVALUATION.md) covers measuring all three workloads under a single approved budget and checking the results offline. The default test commands use simulated providers.

If a safety issue occurs, end capture on the device and [stop the rehearsal](docs/ADULT_REHEARSAL.md#stop-a-rehearsal). Record the stop in the private folder for built-in practice and save the offline worksheet separately. Keep the original files for review.

For an adult trial without glasses, build the [separate phone rehearsal app](mobile/README.md#phone-only-rehearsal). The ordinary companion still supports both lesson modes. The [physical phone check](docs/DEVICE_CHECK.md) verifies which app is installed and records phone measurements for that run.

For an independent math review, prepare the [curriculum worksheet](docs/CURRICULUM_REVIEW.md) first. Wait until the educator has saved their judgments before giving them the [method worksheet](docs/METHOD_REVIEW.md), which shows numerical answers. The [safeguarding review](docs/SAFETY_REVIEW.md#prepare-a-blind-review) can run separately. All three open offline in a browser. Reviewers can save a private draft and resume it later. Use fresh forms from the same checkout and keep engineering results with the lead.

Run the engineering examples locally with `.venv/bin/python scripts/review_methods.py baseline`, `.venv/bin/python scripts/review_safety.py baseline` and `.venv/bin/python scripts/review_curriculum.py baseline`. Use fictional material only.

## Local setup

Use Python 3.11 or newer and Node.js. Both Python requirements files use the same tested versions from `constraints.txt`. Run these commands from the repository root.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
(cd mobile && npm ci)
make test-gate
make serve
```

The test command runs the Python suite, Ruff, TypeScript and the companion tests with simulated providers. Use `make test-gate REPORT=fast.json` to save a [verification summary](docs/VERIFICATION.md#reproducing-the-sixth-phase-checks). Choose a new filename for each run. A skipped test fails the check.

For a candidate, use the [six-job verification procedure](docs/VERIFICATION.md#verify-a-clean-checkout). It checks that both Android builds and all four fast runs used the same revision. Before choosing a distribution version, [read the installed codes](docs/UPGRADE_REHEARSAL.md#inspect-an-installed-companion-before-choosing-a-version-code) and [measure a synthetic restore](docs/RECORD_SYNC.md#measure-a-larger-synthetic-restore).

Set server credentials in an ignored `.env`. Use `adb reverse tcp:8000 tcp:8000` on the Android phone. The only routes are `GET /health`, the lesson WebSocket at `/api/v1/glasses/live` and the private record sync at `POST /api/v1/learning-record/sync`. See the [Android setup guide](mobile/README.md).

## Lesson and records

The proposed 13+ pilot covers numeric and algebraic fractions, ratios, and one- and two-step linear equations. Confirm the worksheet readback, ask for guidance, then say “my turn”. To switch worksheets during a lesson, point the camera at the new worksheet and say “read my new page”. Independent answers and explanations are checked locally. After a gap the tutor looks for a fresh parallel exercise. After at least three days with a matching answer and a valid method it looks for a different form of the same skill. If the catalog only offers another example of the same form, the tutor calls it parallel practice. See the [lesson transitions](docs/LESSON_FLOW.md). The existing parent report shows reasoning outcomes, elapsed days on retention checks and the camera source.

Set `EDULENS_RECORD_DB` and `EDULENS_RECORD_KEY_HASHES` to enable private record sync. After a server backup is restored, the updated companion replaces its confirmed history with the server’s copy and sends pending local edits. If another device changes learner preferences while the form is open, load the current preferences before saving. Without a learner key the companion keeps its most recent guest lesson. The reproducible three-learner rehearsal uses a temporary server, three disposable keys and a new SQLite database.

```sh
.venv/bin/python -m pytest tests/api/test_two_lessons.py -q -s --no-cov
```

## Upgrading an existing learner record

Upgrade the server first. Stop the old server and make a verified SQLite backup before starting the new one. Rehearse the upgrade on a copy with a test phone. The server upgrades the database when it opens it, and the companion upgrades each learner’s journal on first use. Do not point an older server at the upgraded file.

Before startup, run `.venv/bin/python scripts/check_record_backup.py /path/to/standalone-backup.sqlite3` on an offline snapshot. It tests the migration twice in a temporary directory. See [comparing recovered copies](docs/RECORD_SYNC.md#check-a-frozen-backup-before-startup) before using it for recovery.

Older companions can still sync ordinary reports. If a timestamp is ambiguous or a preference edit lacks a current version, update the companion and reopen the record. The new app keeps different reports with the same start time separate. The updated companion uses sync format 4. An old queued deletion needs proof of the original report before the server removes it. If proof is missing, check the restored lesson before deleting it. When an offline save could be a copy of a deleted lesson, the phone keeps it aside until the family decides whether to keep a separate report or discard the phone copy. See [record sync and recovery](docs/RECORD_SYNC.md). Keep phones with pending edits intact. If the rehearsal differs from the backup, stop writes and reconcile pending and newly confirmed work before restoring anything.

Exercise IDs 0 through 14 preserve the Android 1.4 catalog. For new exercises, append the next unused ID. To retire a question, set `"retired": true` and keep its original display and ID so past reports remain readable.

## Live model benchmark

To exercise all three workloads locally, run `.venv/bin/python scripts/eval_candidate.py rehearse candidate-results/rehearsal/full --model gpt-realtime-2.1`. Use a new directory for each attempt. This uses scripted answers and invented token counts without a key. The [evaluation guide](docs/MODEL_EVALUATION.md) explains how to compare both configurations, check the recorded prices before a paid run and review each explanation. A rehearsal cannot qualify a model.

For an approved paid run, set `OPENAI_API_KEY` on the server and set `RUN_BUDGET_USD` to the budget for each invocation. A call already sent can exceed the limit. See the [evaluation and review guide](docs/MODEL_EVALUATION.md). Each run starts its own loopback server, reads 20 distinct local worksheet JPEGs and sends the same recognized-question text as the Android client. The reference answer is used only by the scorer. The fixtures exercise printed expressions, including negative values and missing terms. They are synthetic pages.

```sh
.venv/bin/python scripts/eval_pages.py --budget-usd "$RUN_BUDGET_USD"
EDULENS_REALTIME_MODEL=gpt-realtime-2.1-mini .venv/bin/python scripts/eval_pages.py --budget-usd "$RUN_BUDGET_USD"
```

The default model is `gpt-realtime-2.1`. The harness reports exact readbacks out of 20 and median and nearest-rank p95 time from the question to the complete page readback. For each correct readback it also asks for one spoken operation and its operand. Each must match the fixture’s expected first step or a mathematically equivalent operation. The report includes the spoken words for each miss, including answers outside the requested format. This check measures first-step accuracy. It prices actual provider usage by modality, including cached input. The 15-minute estimate assumes **three page reads and twelve guided questions**. Local checks add no model cost. A pass requires at least 18 correct readbacks, a matching first step on every correctly read page, median read time below 2,500 ms and projected cost at most $0.35. Exit code 1 signals a missed or incomplete measurement. Exit code 2 means the key is missing.

Run `.venv/bin/python scripts/eval_session.py --profile core --budget-usd "$RUN_BUDGET_USD"` and repeat with `--profile additional` to measure one continuous session across three synthetic worksheets and twelve guided questions. It checks readbacks and first steps, reports usage and latency to the first and final text events, and includes the other nine explanations for review. Playback acknowledgements are simulated. Both benchmarks use the configured provider and can incur charges. Neither opens the configured record database.

The health response separates local checks, page reads and guided replies. It includes outcome counts, rolling median and p95 latency over up to 1,024 turns per operation, aggregate token cost and calls without usable billing details. Telemetry stores only counts, durations and cost. [OpenAI token pricing](https://developers.openai.com/api/docs/pricing)

## Android distribution signing

For local rehearsals, use the Android setup guide. For a glasses distribution APK, set `MWDAT_APPLICATION_ID` and `MWDAT_CLIENT_TOKEN` to the intended integration before prebuild. Keep both available for Gradle and verification. A local prebuild can use emulator placeholders. Distribution signing rejects missing, zero or stale values. Set `EDULENS_RELEASE_KEYSTORE` to the absolute path of your distribution keystore. Supply `EDULENS_RELEASE_STORE_PASSWORD`, `EDULENS_RELEASE_KEY_ALIAS` and `EDULENS_RELEASE_KEY_PASSWORD` through the build environment. Set `EDULENS_RELEASE_CERT_SHA256` to the expected certificate fingerprint from your trusted release configuration. Keep the keystore and passwords out of the repository.

From the repository root, run the release build and verify the resulting APK. The verifier requires Android SDK Build Tools on `PATH` or in `ANDROID_HOME`.

```sh
(cd mobile && EDULENS_GLASSES_RELEASE=1 npx expo prebuild --platform android --no-install)
(cd mobile/android && NODE_ENV=production ./gradlew :app:assembleRelease -PedulensDistribution=true -PreactNativeArchitectures=arm64-v8a)
.venv/bin/python scripts/verify_android_signer.py --glasses mobile/android/app/build/outputs/apk/release/app-release.apk
```

Run the verifier from the same checkout that produced the APK. It checks the expected certificate, application ID, version name and code, disabled backups and release flags. For glasses it also checks the two packaged resources and their application manifest links. For an update, add `--previous-apk /path/to/previous.apk` to check the previous package, the shared signer and a higher candidate code.

Follow the [upgrade and recovery guide](docs/UPGRADE_REHEARSAL.md) to match the installed companion to the previous APK, save signed-build checks with `--report`, and retry offline edits across both updates on a disposable emulator. Verify the five reports together before reviewing the release. Check certificate history and any rotation separately.
