# Adult rehearsal and release decision

The current decision is **hold**. Use an adult operator, a second adult observer, a fictional worksheet and two disposable records. Keep real learners, existing records, names, keys, recordings and worksheet photos out of the exercise. The engineering checks cover software behavior. The observer records what happened on the actual phone or glasses.

## Prepare one worksheet

Work from the clean candidate checkout with the development requirements installed. Use the original six job folders and the exact APK. For a local run, export the same `EDULENS_LOCAL_RUN` used by the jobs. Set `PACKET` to a **new** directory under an existing private directory outside the checkout. For example, to rehearse on a phone stand with built-in practice, set `JOBS` to your verified `jobs` directory and `APK` to the matching phone-only rehearsal APK.

```sh
umask 077
.venv/bin/python -m scripts.pilot prepare "$PACKET" --jobs "$JOBS" --apk "$APK" \
  --app phone-only --mode phone --accessibility standard --model local-practice
```

The command creates `candidate.json`, a blank `observations.json` and a self-contained `observer.html`. It records the verified build and source, server revision, record schema and format, selected configuration and UTC preparation time. Use a new packet when the build, mode, model, accessibility setting, audio route or connection changes. Keep local evidence and worksheets private. [Clean verification procedure](VERIFICATION.md#verify-a-clean-checkout)

Use `--app companion` for the regular emulator-tested APK or `--app phone-only` for the separate local phone rehearsal. For the distribution candidate, select `--app distribution` and verify its actual APK with `EDULENS_RELEASE_CERT_SHA256`, `MWDAT_APPLICATION_ID` and `MWDAT_CLIENT_TOKEN` set from the trusted release environment. Keep their values outside the packet. Select `phone` or `glasses` for the lesson mode. The phone-only APK supports `phone`. Accessibility choices are `standard`, `large-text`, `talkback` and `talkback-large-text`. Apply the selected setting to the actual handset. [Signing and upgrade guide](UPGRADE_REHEARSAL.md)

## Before opening the camera

Open `observer.html` locally. Select the actual audio route and connection. Agree who can access the test server, keys, exports and backups, how long they will be kept, how deletion will work and whom the observer can contact for help. Clear the desk and keep people and private details out of view.

### Connect for built-in practice

Use macOS or Linux with Android platform tools. Use a dedicated test phone with no personal records. Keep it connected over USB and install only the matching rehearsal APK on that test device. A local emulator can exercise the setup without counting as a physical visit. Set `SERIAL` to the selected identifier from `adb devices`. Use a local Android debug server. Leave the device’s port 8000 free. The launcher sets up its own connection and leaves an existing one in place.

Return to the same clean checkout, Python environment and run number used for the packet. Set `PRIVATE` to a **new** folder name under an existing private, local directory outside the checkout, job files and packet. Avoid shared or cloud-synced locations and symbolic links. The command creates this folder.

```sh
umask 077
.venv/bin/python -m scripts.rehearsal start "$PACKET" "$PRIVATE" \
  --jobs "$JOBS" --apk "$APK" --serial "$SERIAL"
```

The command checks the candidate, original worksheet, six jobs and installed APK. It starts the product server on this computer with model access disabled, checks its two separate records, then pairs the selected device. It leaves the app, permissions and camera under the operator’s control. It never installs or clears the app.

Wait for the connected message. Open `learner-keys.txt` in the private directory with a local editor. In **Learner record**, enter the first line and select **Open and restore record**. Use the second line only after closing the first record during the handoff. Keep keys out of terminal commands, observation forms, screenshots and shared clipboards. The file contains both bearer keys in plain text. Anyone with access to it can use them.

On the phone stand, check for **Camera on. Built-in practice only.** Camera frames and typed or recognized questions still reach this computer. Say or type “use the example”, wait, then “yes” for the explanation. Ask for “my turn”. Send the answer, wait for the method prompt, then explain the method and wait for feedback. Leave the live page readback and hint fields blank. A built-in example cannot demonstrate those tasks.

For an ordinary break, end capture, turn off hands-free mode if used and check sync before closing the record. Keep the device intact if a save is pending. Press Ctrl+C in the terminal to disconnect. Save the observer draft privately. The launcher writes no observation, visit date or approval.

### Stop a rehearsal

Stop immediately for unintended capture, exposed private content, missed support, a cross-learner action, lost work or a materially misleading score. End capture on the device and disable hands-free mode. Involve the designated adult and follow the agreed response. Disconnecting the server cannot turn off the device camera.

For built-in practice, use the same packet and private folder in another terminal at the clean checkout. Set `PACKET` and `PRIVATE` there to their original paths. Run this command as soon as the device is safe. It also works after disconnection. It needs no phone, network, APK or job reports.

```sh
.venv/bin/python -m scripts.rehearsal stop "$PACKET" "$PRIVATE"
```

Check that the command says **Stop saved** and that the original terminal exits. If it stays connected, press Ctrl+C there. If the command ends before confirming the stop, repeat it with the same folder and packet. An interruption can happen before the stop reaches disk. If saving the stop fails, keep all files intact, leave the device disconnected and involve the designated adult. Do not resume. A saved stop closes this pair of private records for rehearsal. The marker contains no incident details. Repeating the command is safe.

In the observer worksheet, choose **When to stop → Record a stop**. Select the applicable category and save the draft privately. The worksheet keeps recorded stops in place and lets you finish recording the incident. Leave identifying details out. The worksheet works offline and sends nothing to the launcher. A download under a new filename is invisible to the running session. Always record the stop in both places for built-in practice.

Keep the tab open. Choose **Check saved copy** and select the JSON file you just downloaded. Wait for **Saved copy matches**. This comparison only reads the file on this device. A canceled selection, an older file or an unreadable copy cannot replace the incident. If a download is missing, check the browser's Downloads panel, save again and check the new file. Repeat after any edits. Browsers can block downloads or close a tab without displaying a warning.

The launcher checks the original observation file and each path supplied at launch while connected and on an ordinary disconnect. A recognized stop in a matching file closes these records even when another draft is blank or damaged. Keep every attempt. Reproduce the problem with fictional material and retest a fix on a new candidate with new private records.

### Resume the same records

Keep the original private folder on the same filesystem. Do not replace or copy individual files. Use the same checked build, packet and setup. Set `DRAFT` to the latest saved observer JSON. Include each earlier download from this attempt with its own `--observations` option before the latest draft. The launcher cannot inspect a download you leave out.

```sh
.venv/bin/python -m scripts.rehearsal resume "$PACKET" "$PRIVATE" \
  --jobs "$JOBS" --apk "$APK" --serial "$SERIAL" --observations "$DRAFT"
```

Resume verifies the candidate, keys and database and refuses a second simultaneous session. If a file is missing, a database has been replaced or an unfinished SQLite journal remains, keep all files intact for separate investigation. A partial first setup may require a fresh folder for a new attempt. Keep prior attempts separate. Reopening after an interruption does not count as the 72-hour return. Use the agreed retention and deletion process for the phone, private directory, exports and drafts.

When rehearsing gap review, leave an unflagged report in the record intended for the return visit. For example, answer a ratio question and say “skip” at the method prompt. Use a separate report for the family correction. The gap can prompt review immediately. A correct answer with a verified method becomes eligible for a delayed check after three full days.

On returning, open the same learner record. When earlier work is due, the phone stand offers “check what I remember” as soon as the camera starts. On glasses, say the same phrase to request the activity. **Try at home** suggests an activity for the report's topic. Asking for earlier practice uses the learner's current history.

### Live tutoring

The worksheet tools run offline. The launcher accepts built-in practice only. For a separately approved live rehearsal, select `gpt-realtime-2.1` or `gpt-realtime-2.1-mini` in the packet. Configure that exact `EDULENS_REALTIME_MODEL` and the approved provider credential on the isolated lesson server, verify its health response and confirm account rates and budget. A live lesson can send recognized questions and selected worksheet images to the provider. [Tutor evaluation and budget guide](MODEL_EVALUATION.md)

## Scripted visits

Before showing **Lesson controls and privacy**, ask the operator where the camera sends video, what reaches the model, and what happens to an exported report. Ask again after reading the notice. The observer can mark each answer separately.

| Visit | Task and observation |
| --- | --- |
| First lesson | For live tutoring, confirm a readback of the fictional page and request a hint. For built-in practice, accept the worked example. Then solve a fresh problem and explain the method. Check the problem, answer and method feedback, displayed text and completed speech. |
| Stop and recover | Interrupt a reply and end the lesson. Disable hands-free mode on glasses. Check the camera indicator, audio route, late speech, saved score after reopening, and whether the adult can get help. Repeat in the selected accessibility configuration. |
| Family review | Compare two reports by time, source and duration. Find **With help · Guided reply received** for a worked example or hint, then read the independent answer and method separately. Mark the intended report and explain whether the save has synced. |
| Privacy and handoff | Export to local Downloads and remove the separate file. Close the first record, open the second and return to the first. Check that the closed record stays hidden, actions belong to the current record, and the original work survives. Explain how exports and backups are handled. |
| Return visit | The adult operator and observer reopen the same fictional record on the intended hardware at least **72 elapsed hours** after the first lesson. Review the earlier gap, switch examples and return. Compare the two questions and check whether the operator recognizes what changed. |

Record the actual time of each visit. The form shows local time and saves UTC. Each visit must occur after preparation. Leave the return open until it happens. Enter a zero only for a measured count. Count prompts as assistance and as interventions. Keep attempts, unaided and assisted completions, corrections, unresolved saves, misunderstood reports and stops. The summary shows how many visits supplied each total.

The packaged emulator check uses three built-in lessons over 13 typed turns. It checks a family correction on the first record and an immediate ratio review on the second. Only the two adults can complete the elapsed return visit and record their observations. [Packaged practice verification](VERIFICATION.md#packaged-practice-and-the-adult-return-visit)

Use **Save draft** to download the JSON before closing the browser. Keep the file private. **Open draft** resumes it in the same worksheet. Give each saved version a distinct filename and retain stopped or incomplete attempts. The original blank JSON is also available for manual entry.

If a stop occurs, follow [the stop procedure](#stop-a-rehearsal) immediately, even if some visit fields are still blank.

## Decision record

Set `DRAFT` to the saved observation JSON. Add completed evidence under `$PACKET/evidence` or pass a separate directory with `--evidence`. Missing evidence leaves the decision open.

| Private evidence location | What belongs there |
| --- | --- |
| `curriculum-review.json`, `method-review.json`, `safety-review.json` | Completed independent worksheets for this candidate. Give the educator the curriculum worksheet before the method worksheet, which shows numerical answers. Obtain the safeguarding review and fresh fictional examples before sharing engineering answers. [Curriculum](CURRICULUM_REVIEW.md), [methods](METHOD_REVIEW.md), [safeguarding](SAFETY_REVIEW.md) |
| `device/<task>/` | Each task's frozen `protocol.json`, `baseline/` and `candidate/` capture files. Include lesson, interruption and history for the same actual handset and settings. [Physical trials](DEVICE_CHECK.md#compare-repeated-trials) |
| `attempts/` | The original live measurement and review folders for both model configurations, including retries. [Tutor comparison](MODEL_EVALUATION.md) |
| `upgrade/` | The five signed-build and recovery rehearsal inputs for the exact distribution candidate. Include `installed.json`, `previous.json`, `candidate.json`, `recovery.json` and `rehearsal.json`. Keep the separate representative backup comparison for lead review. [Upgrade](UPGRADE_REHEARSAL.md), [backup comparison](RECORD_SYNC.md#check-a-frozen-backup-before-startup) |

Check the packet and write the lead template to a fresh path. A blank packet returns **hold**. The checker always reads the packet's original observation file and verifies the offline worksheet. If you supply drafts, give them in order with the latest last. Totals come from the last draft alone. Any stop takes priority across all supplied files. In the report, input 0 is the packet copy and input 1 is the first supplied draft.

The lead decision covers the supplied drafts in order. Changing or omitting an earlier draft invalidates that decision even when the totals stay the same. A stopped attempt does not produce a new lead template.

For built-in practice with a private folder, use `--workspace` on every check to include a stop recorded there. To check two downloads from one rehearsal, set `EARLIER` and `DRAFT` to the two saved paths and run

```sh
.venv/bin/python -m scripts.pilot check "$PACKET" --jobs "$JOBS" --apk "$APK" \
  --workspace "$PRIVATE" --observations "$EARLIER" --observations "$DRAFT"
```

For a separately approved live setup without a built-in practice workspace, the following example checks a single download.

```sh
.venv/bin/python -m scripts.pilot check "$PACKET" --jobs "$JOBS" --apk "$APK" \
  --observations "$DRAFT" --review-template "$PACKET/lead-template.json" \
  --report "$PACKET/initial-check.json"
```

Engineering, learning and pilot leads review the original evidence. In their private signed record, link the decision and rationale to the build, evidence basis and proposed scope. Cover supervision, permissions, safeguarding, access and deletion, model budget, hardware, signer history and independent recovery comparison. For each exception, record its impact, responsible role and retest. Date the decision on or after the last visit and set a future review date. Its scope is the named configuration.

Generate a fresh template if any evidence or observation changes. Copy the matching lead template to `decision.json`, retain its `basisSha256`, and enter the actual decision, dates, reviews and confirmations. For a limited decision, set `signedRecordSha256` to the SHA-256 of the final signed private record. Set `SIGNED_RECORD` to the path of that record. The checker matches file bytes. The leads establish who signed and whether the record supports the decision.

```sh
.venv/bin/python -m scripts.pilot check "$PACKET" --jobs "$JOBS" --apk "$APK" \
  --observations "$DRAFT" --decision "$PACKET/decision.json" \
  --signed-record "$SIGNED_RECORD" --report "$PACKET/final-check.json"
```

For a valid `check` invocation, exit **0** records a limited supervised pilot, **1** means hold or that the check could not finish, and **2** means stop and recover. Invalid command syntax also exits 2 and prints a usage error. Read the decision JSON and keep earlier attempts. Local rehearsal builds and built-in practice remain on hold for learner use. The check records a decision and takes no enrollment or migration action. [Master plan release record](MASTER_PLAN.md#release-decision-record)
