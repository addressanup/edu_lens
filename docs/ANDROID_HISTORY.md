# Android history experiment

Measure the native Android journal and the first usable screen in the packaged companion with 100, 1,000 and 2,500 fictional reports. Each trial uses its own learner key and SQLite database. The server binds to loopback. Keep the files from every attempt. A failed trial still tells us where to investigate.

## Run and verify a batch

Use a clean companion checkout and the same `EDULENS_LOCAL_RUN` number, build and output directory as the [six verification jobs](VERIFICATION.md#verify-a-clean-checkout). Leave the test APK installed on the disposable English-language Android 15 emulator from the companion job. Set `ANDROID_SERIAL` to that emulator. The release app must be absent, with no retained data. Keep device port 8000 free. Run one measurement at a time on an otherwise idle host.

Continue in the shell where `work` points at the results directory outside the repository. The measurement directory here is separate from the six job folders. The Python environment must have the project dependencies.

```sh
set -eu
batch="$(mktemp -d "$work/history.XXXXXXXX")"
make android-history REPORT="$batch/native.json"
make packaged-performance REPORT="$batch/packaged.json"
.venv/bin/python -m scripts.verify_history "$work/jobs/android-companion-1/android.json" \
  "$batch/native.json" "$batch/packaged.json" --report "$batch/summary.json"
```

The [verifier](../scripts/verify_history.py) requires a successful companion job, version 2 of both measurement files, all three sizes and at least three independent trials per size in both files. It checks the revision, run, attempt, dependencies, app version and APK hashes. It recomputes the medians, ranges, interruptions, retries, swipes and frame percentages from each trial. The summary includes hashes of the original three inputs. Preserve them alongside it.

The native experiment clears only the instrumentation package before and after a trial. It measures restore, memory, incremental sync and a single update through the format 4 API. It cuts two replies after the server commits. It checks both retries, the journal after restart and the final database, including preferences, flags and deletions. The packaged experiment installs and removes its own release APK, opens a record with same-time pairs, scrolls and checks that the snapshot and revision stayed unchanged.

## Read the results

A typical three-run batch has nine native trials with 18 interrupted responses and 18 successful retries. Each of the nine packaged trials must show the newest lesson and move to older lessons after each of three swipes. The frame percentage uses the sum of Android’s janky frames divided by all frames across the trials. It can include nearby UI updates.

Both experiments verify the installed test APK around every trial. The packaged experiment also checks the release APK. Before the first trial and after each subsequent one the runner checks the checkout and reads the emulator model, API, architecture, core count, memory, display size and density, font scale, animations and graphics mode. The graphics probe keeps only a category. Unknown graphics modes allow a diagnostic run but block verification. A change in settings stops the batch. Equal categories can still hide differences in drivers and competing work. Record load and run order separately. Compare results on the same machine and keep software and host graphics results separate.

For a short diagnostic, give either Python command `--runs 1 --size 100` and a new `--report PATH`. Use `scripts/android_history.py` or `scripts/packaged_performance.py --apk PATH`. Override the expected instrumentation file with `--test-apk PATH` when replaying an archived build. Without a report path the commands print JSON only on success. An ordinary diagnostic can run without a clean run ID. It cannot satisfy the verifier.

For the historical phase-two comparison, first install the original instrumentation APK on the same emulator and run the native command with `--phase2-baseline`. Without `--test-apk` it expects the original ARM64 digest recorded below. The baseline uses measurement version 1 and the current native experiment uses version 2. Keep that older comparison separate from current verification.

## Visible reports and scrolling

Before each measured tap the [observer](../mobile/modules/edulens-glasses/android/src/androidTest/java/ai/edulens/glasses/PackagedHistoryPerformanceTest.kt) checks that the enabled button fits in the visible area. It requires at least three readings with unchanged bounds and window across 150 ms. A moving target restarts this wait. It sends one touch per control. Preparatory scrolling and settling stay outside the two response times.

The first clock starts at the touch on **Open and restore record**. It ends when Android accessibility exposes both the confirmed save and the topic. The second runs from the touch on **Browse lesson history** to observing the correct newest row in the history window. Each observation has a 15-second limit and a 40 ms pause between polls. The times include observation overhead. TalkBack narration and exact pixel presentation need separate checks.

A lesson number comes from its position in the list. To check the record at that position, the runner assigns each fictional lesson a unique duration in seconds equal to its expected number. Reports are ordered by descending start time and ascending ID within a tie. The observer reads both values from the top visible row on opening and after each swipe. For example, lesson 1,000 must show 16m 40s. The saved numbers and durations must agree in all four observations. This checks the sampled rows. The separate packaged selection test checks a correction and deletion on two reports with the same timestamp.

The observer waits for a steady row and scroll area, sends each gesture once and checks that Android accepts the input events. It waits for the press and release. During the 350 ms drag it sends movement events without waiting for the app to finish each one. It allows 650 ms for the initial fling before reading the screen again and requiring a steady row. The observer reads the app’s cumulative frame counters before the first swipe and after the last row settles. Only the differences for the same process and counter start time enter the result.

Keep results from different observers separate. Earlier measurements used a reset, different gestures and a common duration for every lesson. Even with the same APK, waiting for each individual movement changed the frame counts. Compare the same observer, gestures, input histories and emulator settings. A lower fraction of slow frames after changing the measurement procedure does not show that the app got faster.

## Investigate an interruption

A new report path is reserved before the device work begins. Each checkpoint replaces the preceding file only after the new JSON has been written. A normal failure exits unsuccessfully with `outcome` set to `failed`. An abrupt process exit can leave the last checkpoint marked `incomplete`. Inspect `stage`, the report count in `size`, the one-based `trial` and earlier measurements in `partialTrials`. A setup or final check has no active trial. Neither state has a success summary. Preserve that file and use a fresh directory for a repeat. Never assemble a batch by combining individual successes from different attempts.

If the observer cannot establish a stable button, the stage is `restore-control` or `browse-control`. Android can reject a touch (`touch-rejected`) or swipe (`swipe-rejected`). If the history window never becomes visible, `history-not-opened` cannot tell us whether the app received the tap. Once the window appears, `history-no-rows`, `history-load-failed` and `history-wrong-newest` distinguish an empty observation, an explicit failure and a missing expected newest lesson. A swipe that fails to advance or settle gives `history-swipe-stalled`. A wrong duration on an older row gives `history-wrong-row`. Inconsistent frame samples give `frame-counters`. If an error during cleanup masks an observer failure, `observationFailure` preserves the earlier code alongside the later stage. No automatic retry can turn those failures into a pass.

Agree on physical device timing and memory budgets before qualification. These emulator observations alone cannot establish a phone performance limit or justify a change in storage.

## Third phase on 12 December 2026

### Android journal

The phase-three candidate and a fresh build of phase two each completed three independent trials per size on the same API 35 ARM64 emulator. It used two cores, 2 GiB of RAM, 720 × 1,600 at 280 dpi, and disabled animations. Candidate instrumentation SHA-256 was `c017cf3d93e990af234af15d4bc493ba8ba8fabc11e8afb98ad3ca976671f87a`. The phase-two control was `ac6df389e9f2101ef2e39ca2052236e9b4c5fe9855708213d6154d5b7729610a`. Tables show medians and ranges. Time is in milliseconds and peak process memory is in KiB.

| Reports | Cold restore | First native report | Peak sampled PSS | Unchanged sync |
| ---: | ---: | ---: | ---: | ---: |
| 100 | 230.3 (88.4–236.1) | 231.4 (89.3–239.7) | 61,422 (60,796–61,889) | 10.8 (9.5–18.5) |
| 1,000 | 206.8 (189.0–600.2) | 209.1 (189.8–601.7) | 67,812 (67,667–67,816) | 13.9 (11.8–40.9) |
| 2,500 | 533.4 (301.7–954.2) | 534.8 (302.5–955.7) | 79,566 (79,455–79,610) | 20.2 (7.0–22.8) |

| Reports | Add one report | Index work | Checked commit | Loopback server | Phase-two control, add one |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 39.2 (23.7–43.4) | 0.20 (0.09–0.22) | 17.7 (4.5–18.2) | 6.3 (4.3–11.0) | 108.4 (15.6–170.9) |
| 1,000 | 27.2 (26.5–51.7) | 0.17 (0.16–0.18) | 13.4 (12.8–22.3) | 4.3 (3.7–9.4) | 33.2 (29.7–75.6) |
| 2,500 | 51.2 (25.2–77.3) | 0.13 (0.10–0.35) | 33.6 (17.2–54.5) | 5.3 (2.2–6.0) | 222.8 (167.8–1,160.3) |

All nine completed candidate trials added one report with zero full index rebuilds. After the 18 intentional interruptions, the phone and server agreed on the contents, deletion, pending work, family flags and single accepted preference change. At 2,500 reports the median retry after restart took 101.8 ms (99.1–107.2). Retrying the full snapshot took 286.6 ms (264.0–392.3).

The host was under variable memory pressure. One-minute load averages at the start of the three completed batches ranged from 14 to 19. Earlier attempts stalled at instrumentation startup, including the final restart in a 2,500-report batch. Those batches produced incomplete evidence and were repeated in full for the affected sizes. The phase-two control's 2,500-report cold restore varied from 547.9 to 5,481.4 ms. The runs cannot establish a speedup or a phone performance budget. Check write latency on a quiet physical phone before changing storage. The checked commit protects pending work.

### Packaged app

Three fresh installs per history size used the [phase-three APK](VERIFICATION.md#third-implementation-phase) on the same emulator. Each trial reached the correct newest report, moved to older lessons after each of three swipes and left the server snapshot and revision unchanged. Times include observing accessibility nodes. The frame count combines the three trials at each size.

| Reports | First visible report, ms (range) | Open history, ms (range) | Janky frames / total | Janky share |
| ---: | ---: | ---: | ---: | ---: |
| 100 | 176 (162–1,088) | 322 (151–331) | 82 / 487 | 16.84% |
| 1,000 | 231 (215–334) | 198 (146–265) | 79 / 507 | 15.58% |
| 2,500 | 352 (321–1,444) | 249 (219–271) | 43 / 550 | 7.82% |

The first 100-report trial recorded 62 janky frames out of 107, compared with 12 of 186 and 8 of 194 in the repeats. All three are included. The load and frame count varied enough that the smaller history's higher percentage cannot be attributed to its size. The two repeats at each size used the repository command with its ordinary timeouts. Recheck on the target hardware with a fixed workload and a pre-agreed frame budget.

### Server and database

The [loopback experiment](../scripts/measure_history.py) used format 4 with three fresh server trials at each size. All nine passed the retry and SQLite integrity checks. On the first trial at each size, a second writer held the database lock until the API returned HTTP 503. The last column includes the whole request and SQLite's five-second busy timeout. It does not estimate normal write latency.

| Reports | Full body (bytes) | Unchanged (bytes) | One flag (bytes) | Median request through decode for one flag (ms) | Blocked write to HTTP 503 (ms) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 35,225 | 237 | 626 | 4.1 | 5,320.7 |
| 1,000 | 350,136 | 238 | 653 | 3.4 | 5,287.7 |
| 2,500 | 874,986 | 238 | 627 | 4.1 | 5,320.2 |

This fixture contains paired timestamps and different lesson bodies from the native trial. Compare payloads within each experiment.

## Second phase on 12 December 2026

All nine trials passed the device and server comparisons. Across the 18 intentional interruptions, no pending change disappeared, no preference was applied twice and no deleted lesson reappeared. The table gives medians with the observed range in parentheses. Times are in milliseconds. Memory is sampled peak process PSS in KiB.

| Reports | Cold restore | First native report | Unchanged sync | Add one report | Peak PSS |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 62.5 (55.3–67.3) | 63.5 (56.5–69.0) | 6.8 (6.0–8.6) | 12.1 (11.4–13.9) | 66,925 (66,768–67,513) |
| 1,000 | 147.7 (141.4–155.6) | 148.7 (142.2–156.6) | 7.6 (7.3–11.6) | 29.2 (28.3–39.6) | 74,003 (73,970–74,017) |
| 2,500 | 332.8 (301.9–367.3) | 333.5 (302.6–368.2) | 10.1 (7.2–20.4) | 65.2 (53.0–75.0) | 85,764 (84,964–85,802) |

| Reports | Retry after restart (ms) | Retry full restore (ms) | Full response (bytes) | Unchanged response (bytes) | One-report response (bytes) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 39.9 (36.7–40.3) | 20.5 (17.5–21.1) | 35,597 | 237 | 588 |
| 1,000 | 59.6 (54.8–86.4) | 111.3 (104.9–207.6) | 354,718 | 237 | 589 |
| 2,500 | 100.8 (93.2–101.0) | 246.2 (245.6–250.0) | 888,068 | 237 | 589 |

The largest single-report update took a median of 65.2 ms even though the backend took 4.4 ms and returned only 589 bytes. Profile the phone's journal update, indexing and write time before changing the transport or adding paging. This experiment alone cannot identify which part accounts for the difference.

The debug instrumentation APK came from the [second implementation phase](VERIFICATION.md#second-phase-local-evidence) based on `dd9e5b3`. Its SHA-256 was `fa4d9e01f52856e57bdbc08e5598bdec527b856146f939f0f0e79e2c0294b52c`. The emulator reported `sdk_gphone64_arm64`, API 35 and arm64-v8a, with two cores and 2 GiB of RAM. The host was busy, with a one-minute load average between 22.6 and 28.4 at the start and end. There was no agreed device budget. Treat the measurements as a local baseline and repeat them on each supported phone.

## What is measured

| Measurement | Boundary |
| --- | --- |
| Cold restore | Android elapsed time from opening a new learner journal to completion of the first successful full sync. Process launch, login UI and server fixture preparation occur before timing. |
| First usable native report | From that same start until the latest report is indexed, parsed and checked, as the bridge would need it. React rendering and user interaction have separate timings. |
| Process memory | Baseline and largest sampled proportional set size in KiB, including shared pages proportionally. Java heap usage is reported in bytes. The sampler runs during restore at roughly 30 ms intervals plus the time for each OS measurement, and takes a final sample. Shorter spikes can be missed. These are whole-process values on a debug instrumentation build. |
| Unchanged sync and one-report update | Time for a native refresh with no history changes, then time to queue and confirm one additional report. The proxy records request and response JSON bytes and loopback backend time for both and for the cold restore. Byte counts exclude HTTP headers. Backend time includes application processing and loopback delivery to the proxy. |
| Restart and restore retry | Native elapsed time for reconnecting with durable pending work after a process restart, and for retrying a failed full restore while preserving an offline edit. |

The candidate splits `oneReportSyncMs` into `oneReportLocalSaveMs` and `oneReportRefreshMs`. Local save includes constructing the test report, updating the in-memory preferences and updating the sorted history. Android schedules that preference write asynchronously. Refresh covers the following request through the checked acknowledgement commit.

Both `cold` and `oneReport` also report `IndexMs` for measured history-index work, `IndexRebuilds` for full preference scans and sorts, `ApplyMs` for applying a response, and `CommitMs` for the synchronous preference commit inside that operation. A commit can include waiting for an earlier disk write. The index timers can run during save, refresh or response application. These are nested measurements. Compare them within their enclosing operation. The existing loopback server time is measured separately on the host.

For a single local save with a warm index, Android inserts the new item into a copy of the sorted history. On acknowledgement it reuses that history and removes exactly the pending operation that matched the upload. The experiment requires zero full index rebuilds on this path and still checks the saved report. A full restore, remote addition, deletion, or burst of offline additions can rebuild the index from the journal. The same journal format and checked disk commits apply in each case.

## Recovery checks

After the one-report update, the native test stages a new save, a family flag, a deletion and a preference change. The production server commits them. The proxy closes the connection halfway through the response body, leaving the phone without an acknowledgement. Instrumentation ends, the runner force-stops the test package, and a second instrumentation process opens the same journal. The test verifies that the connected session expired and the pending operations survived. It reconnects twice and checks every report, score, flag, deletion and the preference revision.

The second process then invalidates its cursor in its disposable journal and queues another flag. The proxy cuts the replacement snapshot halfway through its response body. The test checks the existing local history and pending flag before retrying. It checks the final journal again, and the host separately compares database contents and mutation receipts. Both deliberately interrupted requests must keep the same cursor when retried.

This measures the instrumented native path on the selected emulator. It does not measure scrolling frame rate, React first paint, SQLite lock wait, physical-phone memory pressure, Android process death during a preferences disk commit, or an in-place signed APK upgrade. Record the emulator model, RAM, API level, ABI, build revision and competing load with results before using them for a release decision. See [the runner](../scripts/android_history.py) and [the native experiment](../mobile/modules/edulens-glasses/android/src/androidTest/java/ai/edulens/glasses/HistoryExperimentTest.kt).
