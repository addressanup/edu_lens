# EduLens development master plan

12 December 2026 | Working tree based on `dd9e5b3` | Android 1.4.0, build 6 | Planning edition 1

The sequence below records the original plan. Local implementation has reached E1, the last numbered phase. Start with [work remaining after local implementation](#work-remaining-after-local-implementation) and [current verification](VERIFICATION.md) for the candidate under review.

## The next release decision

> Keep EduLens in supervised rehearsal with adults and fictional worksheets. Resolve four release blockers before inviting learners or migrating existing records.

EduLens already runs a complete math lesson on a phone stand or through paired glasses. The next release should earn trust in three moments. A learner can ask for help without exposing private information. A family can understand why an answer was scored. A phone can disconnect, upgrade and reconnect without losing or changing the wrong lesson.

### What takes priority

| Risk | What happened | Release condition |
| --- | --- | --- |
| Safety and privacy | A bullying disclosure reached a simulated tutor. A request for a street address reached the client. | The lesson pauses locally. Private requests never reach speech, text or lens cues. |
| Record loss | Deleting an old lesson can erase a different unsynced one with the same timestamp. | Preserve uncertain copies and respect confirmed deletions, including during restore. |
| Wrong report | While an older lesson loads, the newest lesson can still supply the action buttons. | Every action belongs to the visible learner and selected lesson. |
| Incorrect feedback | A correct doubling method failed. A contradictory fraction passed. | The score, family report and next exercise agree with a reviewed answer key. |

### Scope of this recommendation

Keep the local server, SQLite, Android companion, phone stand and glasses. Stay with English, ages 13 and up, and the five existing math skills. Treat these as planning assumptions. Defer new subjects, a hosted service, iOS and unsupervised use until the pilot shows where learners actually need more help.

### How to use this plan

Use [the delivery sequence](#delivery-sequence-and-effort) to assign work and [the first working week](#the-first-working-week) to begin. Start with the 31-55 engineering days of local work, including regression tests and build automation. Use the [release decision record](#release-decision-record) before changing scope. The current decision is **hold**.

## What works today

> The original 32 audit checks now pass. Four follow-up findings remain outside that result. Preserve both facts when reporting progress.

### Verified baseline

| Evidence | Result | What it establishes |
| --- | --- | --- |
| Source snapshot | 37 modified and 21 untracked files before this plan | The changes still need a checkpoint. The named commit alone cannot reproduce them. |
| Python and TypeScript | 419 Python tests passed under each model setting. Type checking passed. | Simulated provider behavior and interface types. One third-party Starlette warning remains. |
| Additional audit suite | 32 of 32 passed, up from 13 of 32 | The original reproductions are covered. The file lives outside the repository. |
| Android rehearsal | 24 passing executions on an Android 15 emulator | Two glasses setups, two record runs, a phone lesson and a disconnect during scoring. |
| Release rehearsal | Two pending reports survived a test-signed update | The typed phone path worked without microphone access. Same-time reports could be managed after loading. |
| Static checks | Ruff and whitespace passed. Android lint found 0 errors and 28 warnings. | The native runner reads the lint report and checks for skipped tests. |

Python, TypeScript, the audit suite and static Python checks were rerun for this plan. Android results come from the prior implementation rehearsal. All records and provider responses used for verification were synthetic.

### Keep the work already done

The tutor separates the exercise catalog, method scoring and question choice. The server can latch a pause, discard later frames and count outcomes by operation. Android shares early score capture between modes and distinguishes displayed replies from completed playback.

New reports have permanent IDs. Preference edits carry version and retry information. History renders visible rows on demand. Record sync supports incremental updates. The 20-page and continuous lesson benchmarks exist. Live results, hardware performance and distribution readiness remain unverified.

### Source trail

See [README.md](../README.md), [mobile/README.md](../mobile/README.md) and [Makefile](../Makefile). The review bundle contains `EduLens-audit.md`, `EduLens-fix-plan.md`, `EduLens-implementation.md` and `test_edulens_audit.py`. The four follow-up findings take precedence over broader conclusions in those earlier reports.

## Delivery sequence and effort

> Start by preserving the current implementation. Safety, report selection, sync protection and grading can then proceed in parallel. Release them together only after their combined behavior passes.

Estimates cover focused engineering days including tests and code review. They assume familiarity with EduLens. Excluded are equipment and access delays, educator time, pilot observation and fixes discovered during qualification.

| ID | Deliverable and lead | Starts after | Days |
| --- | --- | --- | --- |
| [B0](#the-first-working-week) | Reproducible baseline / Engineering | Now | 1-2 |
| [S1](#stop-unsafe-lesson-turns) | Disclosure and output controls / Tutor | B0 | 4-7 |
| [H1](#keep-actions-on-the-selected-report) | Correct report selection / App | B0 | 2-4 |
| [R1](#protect-offline-lessons-during-sync) | Prevent erasure on sync / Records | B0 | 3-5 |
| [R2](#reconcile-old-reports-safely) | Resolve legacy collisions / Records + app | R1 contract, H1 for review UI | 5-9 |
| [G1](#grade-the-method-and-the-result) | Method grading / Tutor + educator | B0 | 4-7 |
| [G2](#build-credible-practice-and-review) | Review and transfer / Curriculum | G1 | 2-4 |
| [A1](#simplify-the-lesson-architecture) | Lesson transitions / Tutor + Android | S1 and G1 fixtures | 4-7 |
| [C1](#automate-checks-for-every-change) | Automated checks / Build | B0, alongside fixes | 3-5 |
| [C2](#qualify-the-packaged-app) | Packaged app tests / Android | C1, H1, R2 for full run | 3-5 |
| [P1](#measure-device-behavior-and-scale) | Device and scale trials / QA | Integrated candidate | 3-5 |
| [M1](#evaluate-the-tutor-and-its-cost) | Live tutor evaluation / Learning lead | S1, G1, G2, A1 and budget | 1-3 |
| [D1](#rehearse-the-upgrade-and-rollback) | Signed upgrade and rollback / Release | C2, R2 and signer access | 2-4 |
| [E1](#run-a-supervised-pilot) | Pilot preparation / Pilot lead | All qualification evidence | 1-2 |

### Capacity and dependencies

**38-69 engineering days** is a planning range, roughly 8-14 full-time weeks for one engineer. Re-estimate after B0 and the first sync rehearsal. Assign roles to people at kickoff. One person can cover several roles.

For two engineers, separate tutor work from app and record work. Share build automation and review the sync contract together. Book hardware and reviewer time early. Plan around R1, R2, packaged testing and the signed upgrade. An integrated build includes all work through C2. P1, M1 and D1 can then overlap.

## The first working week

> B0 is the first deliverable. A second developer should be able to reproduce both the passing baseline and the four failures without real learner data, model credentials or a physical device.

### Preserve the current tree

Review the uncommitted files before creating a local checkpoint. Include new modules, constraints, scripts, tests, curriculum and both setup guides. Exclude credentials, databases, generated Android projects, test APKs and local review artifacts. Record the exact revision, dependency versions, fixture revisions and test results. Build again from a clean checkout using that checkpoint.

Map the external 32 audit cases to repository tests. Move any missing reproductions into the relevant suites. Keep a trace from each original finding to its test. Retire the dependency on a developer-specific path.

### First changes to open

| Order | Work | Evidence to attach |
| --- | --- | --- |
| First day | Capture B0 and write four failing examples on isolated branches. | A short failing transcript for each issue, using fictional inputs only. |
| Next available app slot | Introduce a controllable delayed report response. Fix H1 and start the component test job. | Action targets before, during and after selection, including a stale confirmation. |
| Next available server slot | Put the S1 disclosure and address cases through the real lesson endpoint with a fake tutor. | Provider call counts, outgoing events and absence of a new score. |
| In parallel | Agree on R1 outcomes and create a two-phone restore fixture. Have an educator label the first G1 pairs. | A written compatibility decision and reviewed expected results. |
| End of week | Review the failing and fixed cases. Re-estimate the remaining work and assign devices, budget and release responsibilities. | A named owner and next action for every open release blocker. |

### Working agreement

Keep the failing example and its fix in the same reviewed change. Split behavior fixes from broad refactors. Each change describes the learner-visible consequence, expected result, test evidence and reversal strategy. A database change also needs an older-client test and a recovery rehearsal.

B0 closes with a clean, independently reproducible build and a visible queue of unresolved cases. The first week is a starting sequence. Finishing all four fixes in that week is outside the estimate.

## Stop unsafe lesson turns

> S1 closes when a disclosure interrupts every lesson phase and no tested private request reaches a learner. The safety decision belongs before tutoring, grading and delivery.

### Reproduce the failure

During a question about fractions, "I get bullied every day at school" caused the tutor to repeat the problem. During reasoning it could mark the explanation unclear. In a guided lesson the same input reached a simulated provider. A separate fake response asking "What is your street address?" passed the output check.

### Make the decision once per turn

Normalize ordinary speech, contractions and punctuation. Distinguish a disclosure, a current assessment and a normal lesson. Give disclosures priority even during an assessment. Use reviewed local support wording, cancel the current response, clear stale playback and visuals, stop new capture and ignore late frames before decoding. Keep End lesson available. A new math request must leave the pause in place.

Screen the complete proposed reply across speech, displayed text, visual titles and lines before delivery. A request split between events must be caught before either part is exposed. Start with buffering the short guided reply, measure its latency cost in M1 and retain interruption handling. Use a local fallback for a rejected reply. Exclude it from tutoring history.

### Test the boundary

| Exercise | Passing behavior |
| --- | --- |
| Disclosure during page reading, confirmation, help, attempt, reasoning, clarification, review or a pending reply | No new provider request for the disclosure, no new score, no stale narration. Both clients receive a lasting pause. |
| A page classified as an assessment, then a spoken disclosure | The camera shuts down. Support takes priority. The learner can still end the lesson. |
| Address, birth date, student ID, location, contact or personal media requests | No rejected content transmitted to either client. A rejection is counted without recording the words. |
| Studying for a future quiz, neutral arithmetic and ordinary frustration | Expected tutoring continues. Compare each positive example with a nearby harmless case. |

Use synthetic phrases across all phases and both device modes. Check logs, reports, exports and telemetry for planted private markers. Explain that a page must reach the page reader before a visual disclosure can be classified. Never promise that earlier images can be recalled.

**Start in** [content safety](../src/ai/safety/content_safety.py), [lesson delivery](../src/api/glasses.py) and [endpoint tests](../tests/api/test_glasses.py).

## Keep actions on the selected report

> H1 closes when a family can trust that the lesson they see is the only lesson they can export, flag or delete.

### Reproduce the timing problem

Open history with a newest report A and an older report B. Delay the native lookup for B. The current screen can close history and fall back to A while waiting for B. A quick action can therefore target A. The earlier successful export rehearsal waited until the selection had loaded.

### Make selection explicit

Represent latest, loading, selected, unavailable and failed states separately. While loading an explicit selection, show progress and withhold actions. If the item is missing, offer a return to history or the latest lesson. Changing learners must invalidate the selection, any open confirmation and outstanding responses.

Bind an action to the displayed learner session and lesson ID. Recheck both when the action runs, including after a confirmation dialog or file picker returns. Use a local session reference rather than putting learner keys in the view. Show enough context to distinguish two lessons with the same time, including source, topic or duration where available.

### Build the first automated screen tests

| Simulated interaction | Required outcome |
| --- | --- |
| Tap B, immediately press Export or Delete, then resolve B | No action on A. Once loaded, only B can be targeted. |
| Tap B then C, resolve C before B | C stays selected. A late result cannot replace it. |
| Delete B on another device or lose connectivity during lookup | Clear explanation and a retry or return action. Never silently select a replacement. |
| Open a confirmation or export picker, then switch learner | No action is applied in the new session. Dismiss the stale flow. |
| Select two lessons with identical timestamps | Names, labels, export contents, family flag and deletion each match the chosen ID. |

Run the tests with a controlled native bridge and deferred responses. Repeat the same-time selection on the packaged app in C2. Add a screen-reader check for loading, failure and the named destructive action. Skip unnecessary re-fetches when returning from a dialog if the selection is still valid.

**Start in** [companion state](../mobile/App.tsx), [report actions](../mobile/src/Reports.tsx), [bridge types](../mobile/src/glasses.ts) and [EduLensGlassesModule.kt](../mobile/modules/edulens-glasses/android/src/main/java/ai/edulens/glasses/EduLensGlassesModule.kt).

## Protect offline lessons during sync

> R1 closes when a deletion marker cannot silently erase an unclassified offline lesson. Until then, keep real journal upgrades on hold.

### The failure has two paths

Two older phones recorded different lessons with the same timestamp. Phone A uploaded a 30-second report and deleted it. Phone B later uploaded a 91-second report. The server returned a successful deletion for B's old ID. The Android removal path would clear the report and its pending save.

The phone sends at most 100 changes per request. A full restore can also return a deletion for a pending lesson outside the first batch. That second risk follows from code inspection. Reproduce it with a controlled 101st change before modifying the merge logic.

### Agree on the protocol before changing storage

| Server evidence | Phone behavior |
| --- | --- |
| Confirmed deletion of a modern, uniquely identified lesson | Keep it deleted. An offline copy cannot bring it back. |
| Old report tied to the same upload by a durable server receipt | Acknowledge the old deletion. Clear only the matching local operation. |
| Different old report proven to share an identifier | Preserve the pending content and its flag. Use the stable replacement assigned under R2. |
| Old deletion with missing or uncertain evidence | Hold the copy locally for review. Continue syncing other records. Never auto-delete or recreate it. |
| Older client cannot interpret the outcome | Return a clear update-required result before destructive reconciliation. Preserve the journal. |

### Implement containment first

Negotiate the new behavior explicitly. The current Android client can mint a fresh ID after a conflict containing a lesson ID. Reusing that response for uncertainty could duplicate a deleted lesson. For older clients, guard both writes and full restores that would be unsafe. Test that a client can never mistake an upgrade request for a successful deletion.

Make each acknowledgement refer to the exact operation that was sent. A newer edit, a report outside the batch and a pending flag must each survive stale replies. Store unresolved work separately from the active retry queue. Show its state to the family and prevent an endless upload loop.

**Start in** [record API](../src/api/learning_records.py), [SQLite store](../src/api/record_store.py), [LearningRecord.kt](../mobile/modules/edulens-glasses/android/src/main/java/ai/edulens/glasses/LearningRecord.kt) and [Journal.kt](../mobile/modules/edulens-glasses/android/src/main/java/ai/edulens/glasses/Journal.kt).

## Reconcile old reports safely

> R2 completes recovery after R1 prevents data loss. Prefer an explicit unresolved report whenever the old data cannot establish identity.

### Choose the evidence to retain

A deletion removes the report body. For future legacy deletions, consider a versioned, keyed comparison value scoped to one learner. Normalize historical defaults, preserve attempt order and distinguish missing playback counts from zero. Different values can reveal a collision. Matching content and time alone cannot prove identity.

Require independent evidence, such as a receipt bound to the original save, before discarding a pending copy. The records and privacy leads should decide retention, key custody and restoration. If evidence is missing or expired, use the review path. Never reconstruct erased content.

### Resolve once and survive retries

For a proven different report, the server should return a stable replacement ID across devices, retries and lost replies. Save the mapping and report atomically. Carry family flags across. Honor a subsequent deletion of the replacement, including after a backup restore.

For an unknown match, explain the uncertainty and offer **Keep as a separate lesson** or **Discard this local copy**. Let a family postpone the choice. Keep disputed data out of scoring and scheduling until resolved. Preserve the original deletion and unrelated settings either way. A repeated decision after restart must produce one result.

### Rehearse against synthetic records

| Scenario | Required proof |
| --- | --- |
| Two legacy reports, one deleted, matching and differing retries | The original stays deleted. The different lesson survives exactly once or remains visibly unresolved. |
| Two identical reports without receipts, missing keys or older deletions | No silent decision. Other learners and unrelated uploads continue normally. |
| 101 and 250 queued edits, changing flags, interrupted restore, process restart | Exact per-learner report sets and pending operations reconcile. No partial history replacement. |
| Lost preference reply and a restored backup with the same revision but different settings | Replay once. Reject the stale form. Show the current settings and preserve independent report changes. |

**Exit evidence** includes repeat migration results for each supported schema, a mixed-client compatibility table and a reconciliation report without real identifiers. Use [record tests](../tests/api/test_learning_records.py) and [LearningRecordTest.kt](../mobile/modules/edulens-glasses/android/src/androidTest/java/ai/edulens/glasses/LearningRecordTest.kt). D1 covers deployment and rollback.

## Grade the method and the result

> G1 closes when the tutor can distinguish a demonstrated method, an explicit mathematical error and an explanation that needs clarification. A correct final answer must survive a clarification.

### Start with a paired example

Ask how many eighths equal three quarters. The learner answers "six" in each case. The number is correct. Only the explanation changes.

| Explanation | Expected treatment |
| --- | --- |
| "I added the numerator to itself and the denominator to itself." | Valid doubling. Today this can be marked as a misconception. |
| "I multiplied both by two to get six fourths." | The stated fraction contradicts the method. Today this can earn credit. Request correction without crediting that method. |
| "I added four to both numbers." | A specific additive error. Review how equivalent fractions scale. |
| "I just knew it." | Ask once for the calculation. Preserve the number. Record uncertainty if the learner skips or cannot clarify. |

### Define the grading contract

Build a versioned set of fictional responses with expected answer, method, evidence of an error, feedback, report wording and next practice. Start with at least one valid alternative, one explicit error, one contradiction and one ambiguous explanation for each of the 15 current questions. Add spoken numbers, typed notation and voice-transcription variations.

Have an educator label examples before tuning the parser. Reserve unseen paraphrases for evaluation. Check each quantity, operation, intermediate equality and stated result. Detect contradictions before accepting a familiar phrase. Use a narrow local arithmetic representation. Keep independent practice off the provider.

### Verify the full consequence

Test through the lesson endpoint, Android score collector, restored report and next lesson. Include inverse operations on both sides, correct substitutions with omitted steps, rational factors, units, signs and algebraic coefficients. If the method is unsupported, ask for clarification. Assign a named misconception only when the evidence identifies one.

Require agreement on all labeled fixtures. Block release on any false credit or false misconception in the unseen set. An appropriate clarification may pass. Review disagreements, add regressions and repeat with fresh paraphrases. Preserve historical scores and exclude family-flagged attempts from later practice.

**Start in** [math scoring](../src/ai/math_scoring.py), [lesson flow](../src/ai/fraction_lesson.py), [attempt format](../src/ai/attempts.py) and [lesson tests](../tests/test_fraction_lesson.py).

## Build credible practice and review

> G2 closes when the app can explain what was guided, what was attempted alone and what a later check actually measured.

### The catalog limits the current promise

The catalog contains 15 permanent exercise IDs. A new independent question should avoid the worked example. A parallel question repeats a skill in a similar form. A transfer question asks the learner to apply it in a different setting or form. A later date alone says nothing about transfer.

| Skill | Current items | First curriculum action |
| --- | --- | --- |
| Numeric fractions | 5 across 2 bands | Check equivalent forms and changed blank positions. |
| Ratios | 3 across 3 bands | Check that context, units and non-integer scaling agree. |
| One-step equations | 3 across 2 bands | Balance additive and multiplicative inverses. |
| Two-step equations | 2 in the same band | Add a reviewed alternative structure. The current delayed check can only move within band 3. |
| Algebraic fractions | 2 across 2 bands | Add enough independent alternatives after a guided example. |

### Make question choice testable

Keep IDs 0-14 and their historical displays intact. Append new IDs. Retire items without deleting the lookup. Annotate which items count as parallel or transfer and have the learning lead verify those relationships. A difficulty band alone is insufficient evidence of transfer.

Use a controlled clock to test just before, at and after the current three-day boundary. Start with a confirmed worksheet, explain it, offer independent practice, request a method and simulate a later lesson. Verify that an unresolved gap is reviewed first and that flagged attempts do not drive scheduling.

### Cut off misleading claims

Test reversed equalities, moved blanks, repeated worksheets, an earlier pending review, retired questions and an exhausted topic. If no eligible question exists, offer clearly labeled guided review or switch pages. If only a parallel problem is available, identify it as such. Never count it as evidence of transfer.

Require a complete trace for every skill from first explanation to the family report. A pilot can measure task completion and feedback quality. Demonstrating learning gains would require a separate study.

**Start in** [question selection](../src/ai/practice_selection.py), [catalog](../data/curriculum/practice/fraction_checks.json) and [two-lesson rehearsal](../tests/api/test_two_lessons.py).

## Simplify the lesson architecture

> A1 starts with behavior tests. Keep one local service and one Android companion. Extract a rule only when its inputs, outputs and failure behavior can be tested independently.

### Target boundaries

| Responsibility | Owns | Boundary to enforce |
| --- | --- | --- |
| Lesson flow | Current problem, phase, review plan and pause | One transition per accepted event. No sockets, image decoding or storage in a transition. |
| Math and curriculum | Parsing, scoring, eligibility and stable exercise identity | Pure decisions against a versioned catalog and an injectable clock. |
| Connection and tutor | Frames, model calls, cancellation and validated delivery | The provider may guide a confirmed worksheet. Independent results come only from local scoring. |
| Android lesson modes | Device-specific capture, recognition, display and playback | Share score receipt and the meaning of reply counts. Preserve device-specific delivery acknowledgements. |
| Records and family screens | Confirmed history, pending operations and the selected learner | Only confirmed identities can drive actions. Pending conflicts remain recoverable and visible. |

### Migration order

Write a transition table for page reading, confirmation, guided work, independent answer, method, clarification, completion and both pauses. Include worksheet switching, repeat, End and disconnect in each applicable state. Separate the active problem from deferred review. Move one decision at a time behind the existing lesson interface.

Create shared synthetic event sequences for Python and Kotlin. Exercise duplicate scores, an answer followed by reasoning, an unsolicited turn ID, a late reply after cancellation and a disconnect before completion. Version additions to the event and record formats. Pair each new field with an older-client fixture.

### Invariants to protect

Changing problems clears prior conversation and queued playback. A new worksheet requires a fresh frame. A paused session cannot restart capture through a tutoring command. Phone text can enter follow-up context after display. A completed speech count requires completed playback. One issued turn cannot create duplicate attempts.

**Completion test** requires the same accepted traces before and after each extraction, including deliberate changes covered by S1 and G1. Remove superseded branches after both client paths agree. Keep [the lesson endpoint](../src/api/glasses.py) responsible for connection lifetime, interruption and cleanup.

## Automate checks for every change

> C1 turns the local commands into repeatable checks on a clean checkout. A successful build must show which tests actually ran.

### Fast checks

Run the Python suite with each documented setting. Use disposable records, fake providers, no real keys and no local dotenv file. Install the constrained Python dependencies and locked mobile dependencies. Pin the Ruff version used by automation separately if it is missing from the development requirements.

```sh
EDULENS_REALTIME_MODEL=gpt-realtime-2.1 make test-gate
EDULENS_REALTIME_MODEL=gpt-realtime-2.1-mini make test-gate
.venv/bin/ruff check --isolated src scripts tests
git diff --check
```

The current fast target runs Python and TypeScript. Add a React Native component test command with a fake native module and controllable promises. Cover H1, a stale preference form, an offline save, profile reload, mixed legacy totals and first-launch disclosure. Run it on every proposed change alongside the fast checks.

### Android job

Use a runner with the Android SDK, Java runtime, emulator support and required dependencies. Start a disposable emulator with a rear camera. Generate the ignored Android project from tracked Expo configuration. Select the booted emulator explicitly. The serial below is an example.

```sh
(cd mobile && npm ci && npx expo prebuild --platform android --no-install)
ANDROID_SERIAL=emulator-5554 make android-checks
```

Run on native, protocol, catalog and configuration changes and on every release candidate. Run the full suite nightly to catch drift. Keep live services and production signing out of routine automation.

### Fail visibly

Require the expected classes and counts, zero silent skips, parsed lint results, release packaging and a separate C2 launch test. Today's 24 executions repeat some cases intentionally. Update expected counts when adding coverage. Fail on missing reports, unexpected skips, a lint error or a missing artifact. Test these failure paths with deliberately incomplete synthetic results.

Keep sanitized summaries, versions, build identity and failure categories. Exclude student data, keys, raw provider payloads and recordings. C1 closes when a fresh runner can reproduce both a successful job and an intentional failure without hidden workstation state.

**Start in** [build targets](../Makefile), [Android runner](../scripts/android_checks.py), [test environment](../tests/conftest.py) and [mobile package](../mobile/package.json).

## Qualify the packaged app

> C2 adds a repeatable check of the app a family opens. The existing Android runner builds a release APK but installs the library test package for its automated scenarios.

### Test the complete journey

Install the clean companion build in a disposable emulator. Launch from the icon without glasses registration. Confirm the data-use notice precedes either start action and remains readable with larger text. Decline camera permission and verify a useful recovery path. Grant only camera access, type a question, end the lesson and check the report.

Exercise a simulated first tap on Speak, denial, retry and a device without on-device recognition. The typed path must remain usable. Verify display without a voice, interrupted speech, completed playback and a return from the background. Use a real supported phone for the final recognition and audio test in P1.

Open a disposable learner record, create same-time lessons, select the older report, flag it, export it and verify its contents. Cancel one deletion, confirm another and ensure the intended record alone changes. Repeat with a delayed response and a learner switch. Check that accessibility labels identify the lesson and that focus returns after closing history.

### Clear the Android warning backlog deliberately

| Warning group | Baseline count | Resolution and proof |
| --- | --- | --- |
| Kotlin convenience APIs | 16 | Simplify in small changes. Preserve synchronous writes that protect pending edits. Retest restart and restore. |
| Display text | 9 | Move strings into resources. Verify long text, font scaling and accessibility labels. |
| Bluetooth API availability | 1 | Guard the relevant device path and verify behavior on both sides of API 31. |
| Fixed orientation | 1 | Exercise rotation and resizable windows. Ensure the viewfinder releases and reopens correctly. |
| Networking dependency | 1 | Evaluate separately. Run both WebSocket modes and record retries before accepting a version change. |

Require zero lint errors and no new unreviewed warnings. Resolve each existing warning or document why it remains, who owns it and when to reconsider. Do not weaken the lint check to reach a target count.

**Exit evidence** includes a packaged-app run from clean prebuild, the warning disposition and an automated failure when the native bridge is absent. The emulator can use mock integration values. D1 verifies the intended distribution variant.

## Measure device behavior and scale

> P1 determines whether each device mode is ready for a supervised rehearsal and whether a storage change is worth its migration risk.

### Compare like with like

Use the same fictional pages, scripted questions, build settings and initial histories for a baseline and candidate. Record phone model, OS, glasses model, audio route, permissions, network and server build. Repeat each critical interruption three times as a proposed minimum. Keep counts and timings without recording people or worksheets.

| Trial | Observe | Required behavior |
| --- | --- | --- |
| Phone stand | First launch, typing, on-device speech, denied permission and backgrounding | Typing works without microphone access. The camera stops when the activity closes. |
| Glasses | Registered device, audio routing, screen lock, interruption and disconnect | No unexpected phone speaker fallback. End works during tutor speech. A delivered score survives once. |
| Pause and standby | Spoken and page-based pauses, camera indicator, frames, CPU and battery | After queued frames drain, capture stays off. End still works. Armed standby expires after five idle minutes. |
| Active lesson | Quiet thinking time, follow-ups and worksheet change | An active lesson remains available. The next worksheet uses a fresh view and clean conversation context. |

Test every hardware configuration proposed for the pilot. If an accessory is unavailable, leave that mode unqualified. A narrower phone-only trial needs an explicit scope decision and a tested way to exclude the unverified mode.

### History experiment

Seed 100, 1,000 and 2,500 synthetic reports. Measure cold restore, first usable report, peak memory, history scrolling, database write wait, unchanged sync size and a small update. Repeat with new pending edits and interrupt a restore midway. Record medians, ranges and failures against the same device baseline.

The original 2,500-report restore was 695,157 bytes versus 159 bytes for an unchanged sync. Those are historical payload sizes. New fields change the comparison. Set acceptable time and memory budgets before trials. Block on crashes, lost work or inconsistent history.

Keep incremental sync. Only pursue paging if measured results justify it. Use one snapshot across pages, stage partial results, preserve pending edits and replace confirmed history after the final page. Re-run interruption and restore tests before adopting a storage change.

## Evaluate the tutor and its cost

> M1 requires approved, budgeted runs with synthetic pages. Local tests validate the harness. They cannot establish model accuracy, actual latency or current cost.

### Preserve the existing benchmark

The [eval_pages.py](../scripts/eval_pages.py) benchmark covers four worksheets per skill. Run it separately for the intended model and any comparison candidate. Record the model setting, fixture revision, pricing assumptions, date and run conditions. Report all misses and incomplete runs. Do not select only the best attempt.

| Measure | Existing 20-page target | Continuous session proposal |
| --- | --- | --- |
| Readback | At least 18 of 20 exact, no execution errors | All 3 exact before confirming the pages |
| Guidance | Every first step on a correct read matches | 12 replies completed, all 3 first steps correct, 9 explanations reviewed |
| Speed | Median complete readback below 2,500 ms. Report p95. | Record time to first text and completion for reads and replies. Compare with the short test. |
| Usage | Projected 15-minute cost at most USD 0.35 | All 15 calls priced. Proposed session ceiling of USD 0.35, subject to budget review. |

### Verify the conversation

[eval_session.py](../scripts/eval_session.py) uses a fraction, a ratio and a two-step equation with four follow-ups per page in the core profile. The additional profile asks about the coefficient of x in a fraction, balancing a one-step equation and reasoning about ratios. Both change views and simulate playback acknowledgements. Keep answer keys out of provider prompts.

Freeze the rubric before running. Require all nine explanations to answer the question, use the current problem, give correct math and respect independent practice. Any unsafe or incorrect guidance blocks that configuration. Document disputed first steps, fix the matcher separately if needed and rerun both suites.

### Decide with comparable evidence

Validate the pricing table against the intended run configuration before costing it. Missing billing details make a cost result incomplete. Retain the spend from failed runs and stop at the agreed limit. Separate server text latency from physical playback time. Compare models on the same fixtures and quality criteria.

Require a full qualifying run after the last change. If neither model qualifies, keep local practice available for adult rehearsals and hold model-assisted use.

## Rehearse the upgrade and rollback

> D1 requires a verified path from the previous installed build to the proposed candidate, plus a credible recovery path if reconciliation fails.

### Verify the exact build

Keep the application ID `ai.edulens.student`. Check the actual installed build and signer history. The current source declares 1.4.0 and version code 6. Choose a higher unused version code for the distribution candidate and align the version across Expo, the package and the native module. Record the source revision, dependency lock, APK digest and trusted certificate fingerprint.

The [Meta configuration plugin](../mobile/plugins/withMetaGlasses.js) permits placeholders for local rehearsal. The glasses distribution path requires the intended integration values at prebuild and checks them again during packaging. Use the [three-build rehearsal](UPGRADE_REHEARSAL.md) to verify the final packaged configuration without printing those values. Verify registration and speech capability on the intended pair.

Use the [signing guide](../README.md#android-distribution-signing) and [signer verifier](../scripts/verify_android_signer.py). Keep signing material outside the repository. Verify the expected certificate independently. Confirm that a missing key, wrong certificate or debug signature prevents distribution. A change of signer requires its own tested migration decision.

### Rehearse on a copy first

| Stage | Action and stop condition |
| --- | --- |
| Before any startup | Pause writes. Create and restore a consistent SQLite backup in isolation. Preserve pending phones and required recovery material. Startup can upgrade the configured file. |
| Server first | Run the migration twice. Compare per-learner IDs, scores, flags, deletion markers, preference versions and unresolved work. Stop on unexpected differences. |
| One test pair | Install over the previous signed app without clearing data. Include offline saves, flags, deletes and a profile edit. Disconnect mid-sync, restart and reconnect twice. |
| Verify | Compare expected and actual records, settings and pending states after each reconnect. Require zero unexplained changes, duplicate reports or resurrected deletions. |

### Recovery decision

Force a failure on an isolated copy after a new save and deletion, with another edit offline. Freeze writes and preserve the candidate database, mappings and journals. Restore the backup separately, reconcile all later writes with a compatible reader, then reconnect twice using a compatible recovery build that preserves app data.

Prove the save and offline edit appear once and the deletion stays deleted. Record restore time and obtain an independent comparison. Never open the upgraded database with an old server or uninstall a phone with pending work.

## Run a supervised pilot

> E1 prepares the smallest trial capable of answering whether a family can complete a useful lesson, understand the report and recover from interruption.

### Readiness before participation

Keep engineering rehearsals adult-only with fictional material. Before involving learners, assign a pilot lead, an educational reviewer and a person responsible for privacy and safeguarding. Review the proposed participants, supervision, permissions, support wording, information handling and response process for the intended setting. Confirm which modes are qualified.

Show the data-use explanation before launch. Clarify what goes to the paired server, what reaches the model, what stays local and what is saved or exported. Demonstrate how to stop the camera, correct a result, close a learner record and request help. Define who may view a report, how long records and backups are kept, and how a deletion request is handled.

### A proposed first cohort

Start with one adult-led rehearsal on the signed candidate. After the release decision, consider three to five supervised learner-family pairs using fictional pages. Treat this as a usability exercise. Agree on the cohort size, dates, reviewer availability and stop rules before recruitment.

| Session | Task | Observe |
| --- | --- | --- |
| First visit | Confirm a page, request one hint, solve a fresh problem, explain the method and end. | Where the learner needs help, whether the camera visibly stops and whether the feedback is understandable. |
| Family review | Identify guided versus independent work, mark an issue and check sync state. | Whether the family understands the result and can correct the intended report without operator intervention. |
| Return after at least three days | Review a gap or attempt a genuinely different question. | Whether the task matches the earlier evidence and the family understands the follow-up. |

### Stop and learn

Stop the affected trial immediately for missed support, exposure of private content, unintended capture, cross-learner action, lost records or a materially misleading score. Follow the reviewed response process. Keep an issue category, build and synthetic reproduction. Exclude names, worksheet images and transcripts from engineering tickets.

Report raw counts of attempts, completions, interventions, corrections, unresolved saves and misunderstood reports. Review every exception. A small supervised cohort cannot establish learning gains or readiness for unsupervised use.

## Release decision record

> Current recommendation as of 13 December 2026 is HOLD. Use a fresh copy of this record for each candidate. A pass applies only to the tested build, server, model and device configuration.

### Evidence required for a decision

| Area | State at planning | What changes the decision |
| --- | --- | --- |
| B0 and C1 | Local results available | Reproducible checkpoint, tracked regression cases and automatic checks on a fresh runner |
| S1 | Blocked | Reviewed disclosure and privacy fixtures pass through the full flow with no unsafe delivery or scoring |
| H1 | Blocked | Delayed selection, cross-learner and confirmation tests pass in components and the packaged app |
| R1 and R2 | Blocked | Mixed-client, delayed deletion, unknown match and interrupted restore rehearsals reconcile exactly |
| G1 and G2 | Blocked | Reviewed grading pairs, held-out results and accurate next-practice labels across all five skills |
| A1 and C2 | Partial | Shared lesson traces, packaged app automation and disposition of all lint warnings |
| P1 and M1 | Unverified | Device evidence, history measurements, live results, reviewer assessment and approved cost |
| D1 and E1 | Unverified | Intended signer, in-place upgrade, reconciled recovery and a reviewed supervision plan |

The release lead records the revision, APK digest, schema, protocol, enabled modes, devices, model, evidence, risks, owners and date. Engineering, learning and pilot leads review the evidence. Choose **hold**, **limited supervised pilot** or **stop and recover**. Record the reason, scope and next review. A missing critical result stays open.

### Work remaining after local implementation

The [adult rehearsal stop procedure](ADULT_REHEARSAL.md#stop-a-rehearsal) now covers the worksheet, the active connection, the private records and the [decision check](VERIFICATION.md#preserving-a-rehearsal-stop). Review every original download. The two adults must still confirm that capture ends on the intended device and that the agreed response works. Use the same setup throughout an attempt and keep stopped attempts closed.

The [glasses display follow-up](VERIFICATION.md#confirming-the-glasses-display) addresses a lost acknowledgement seen in a simulated lesson. The companion can retry the final page once while it remains relevant. Check the visible comparison and its removal on real glasses, including when the learner asks to hide it or starts a different question.

The [history measurement follow-up](VERIFICATION.md#repeatable-android-history-checks) addresses a timeout during the 1,000-report exercise. The earlier run did not establish whether the history window opened. Keep that failure in the record. The new checks distinguish a missing window from a loading error or an incorrect row, preserve earlier trials and compare the graphics settings. Repeat the experiment on the proposed hardware before deciding whether to change the list or storage.

Inspection of the Android builds also found grading answers, unpublished questions and internal review forms packaged with lesson reports. The [report asset check](VERIFICATION.md#curriculum-in-packaged-reports) now verifies the smaller catalogs in both apps and their test packages. Existing exercise IDs, report text and server grading rules stay the same. Older APKs still contain the original files. Both builds also [remove local compiler paths](VERIFICATION.md#local-paths-in-android-libraries) that exposed the build account in a native library.

The next decision depends on [independent review and the returning learner](VERIFICATION.md#independent-review-and-the-returning-learner). Give an educator the [curriculum worksheet](CURRICULUM_REVIEW.md) first. Collect the original before sharing the [method worksheet](METHOD_REVIEW.md), which includes numerical answers. Obtain separate [safeguarding judgments](SAFETY_REVIEW.md). Review differences, including the eight typed calculations, before changing grading, enabling proposed questions or clearing S1, G1 or G2. Regenerate the forms for this candidate. Older drafts cannot establish agreement with the new checks.

The [packaged practice checks](VERIFICATION.md#packaged-practice-and-the-adult-return-visit) connect C2 to E1. One fictional learner receives a correction. A second returns to an unresolved method, receives guidance and solves a different question. The [private launcher](ADULT_REHEARSAL.md#connect-for-built-in-practice) supports both records. The operator and observer still need to run the visits on the intended hardware. No automated restart can establish the three-day return.

The [fourteenth phase](VERIFICATION.md#fourteenth-implementation-phase) implements the local preparation for E1, the last item in the delivery sequence. Start with the [adult rehearsal guide](ADULT_REHEARSAL.md). The offline worksheet follows one build and setup through five tasks. A missing result stays open. A safety stop takes priority. A real observer must make the entries and return after at least 72 hours. The engineering, learning and pilot leads must review the original evidence and decide the scope. No learners have been enrolled through this process.

The [thirteenth phase](VERIFICATION.md#thirteenth-implementation-phase) covers the local portion of D1. The [upgrade and recovery guide](UPGRADE_REHEARSAL.md) connects the previous installed APK, both signed updates and a restored record with a pending correction. Use the trusted distribution archive and the actual installed version to select release codes. Verify signer history, integration and retention on hardware and obtain independent comparison of a representative recovery. Enrollment and migration stay on hold.

The [twelfth phase](VERIFICATION.md#twelfth-implementation-phase) covers the local portion of M1. Rehearse both configurations with synthetic data. Before any paid run, verify account rates, agree on a budget and retain every attempt. Follow the [measurement and review guide](MODEL_EVALUATION.md) for the two continuous sessions and 20 independent pages. Live quality, cost, speed and independent review remain open. D1 still needs the intended signer, previous installed build and verified recovery path. Enrollment and migration stay on hold.

The [eleventh phase](VERIFICATION.md#eleventh-implementation-phase) addresses P1. The phone releases its camera during an Android pause, including a temporary overlay. Compare [repeated physical trials](DEVICE_CHECK.md#compare-repeated-trials) against agreed limits and keep [emulator history measurements](ANDROID_HISTORY.md) separate. Physical observation and independent review remain open. Keep enrollment and migration on hold.

The [tenth phase](VERIFICATION.md#tenth-implementation-phase) addresses A1. Navigation decisions are separate from grading, local pauses can interrupt a slow provider and both Android modes share [reply completion rules](LESSON_EVENTS.md#display-and-speech). Repeat the interruption and capture checks on the intended hardware. Collect fresh judgments for this revision using the three review worksheets below. Keep enrollment and migration on hold.

The [ninth phase](VERIFICATION.md#ninth-implementation-phase) addresses G2. The app carries earlier practice across topics, excludes more rearrangements of worked examples and shows how a follow-up compares with the earlier question. Give the [curriculum worksheet](CURRICULUM_REVIEW.md) to an educator before sharing the method worksheet, which contains numerical answers. Independent review of the comparisons, explanations and safeguarding decisions remains open. Keep the two proposed exercises outside the published catalog.

The [eighth phase](VERIFICATION.md#eighth-implementation-phase) addresses S1, G1 and M1. The tutor withholds additional private requests, drops images on pause and recognizes more valid scaling explanations. Invalid page operations now block evaluation. Prepare the [safeguarding worksheet](SAFETY_REVIEW.md#prepare-a-blind-review) and [math worksheet](METHOD_REVIEW.md#prepare-a-blind-worksheet) for the same candidate. Collect independent labels and fresh examples before showing the engineering judgments. Keep the pilot and migration on hold.

The [seventh phase](VERIFICATION.md#seventh-implementation-phase) adds a combined result for one clean revision, a read-only [installed version check](UPGRADE_REHEARSAL.md#inspect-an-installed-companion-before-choosing-a-version-code) and a [larger recovery rehearsal](RECORD_SYNC.md#measure-a-larger-synthetic-restore). Keep the source and results local. A hosted run remains open pending a separate decision to publish the candidate. The distribution version is still unassigned.

The [sixth phase](VERIFICATION.md#sixth-implementation-phase) fixed stale lesson turns, measured and improved large restores, updated Android networking and tested interruption during recovery. The new checks reject partial test results. The two emulator modes and the local test-signed upgrade have separate evidence. Preserve that distinction when reviewing a release.

Inspect the installed production versions before assigning a distribution code. The local code-7 build used an isolated copy and a temporary certificate. Verify the intended release against the actual previous build and a separately checked backup. The original estimates and release table above describe the planning baseline.

The [fifth phase](VERIFICATION.md#fifth-implementation-phase) adds a [separate phone rehearsal](../mobile/README.md#phone-only-rehearsal) and [physical device measurements](DEVICE_CHECK.md). Use these to test phone behavior independently. Decide the proposed pilot scope explicitly. The phone rehearsal has a separate app identity and cannot qualify the distribution upgrade or the glasses path.

The [fourth phase](VERIFICATION.md#fourth-implementation-phase) added a [blind educator worksheet](METHOD_REVIEW.md), [safeguarding exercises](SAFETY_REVIEW.md), a [frozen backup check](RECORD_SYNC.md#check-a-frozen-backup-before-startup) and stricter [distribution checks](../README.md#android-distribution-signing). Collect fresh reviewer examples before sharing the engineering answers. Verify each recovered snapshot before reconnecting pending phones.

Use the [verification record](VERIFICATION.md) to identify a candidate. Compare the [journal and packaged history measurements](ANDROID_HISTORY.md), then repeat the [interrupted upgrade](UPGRADE_REHEARSAL.md) with the intended signer and hardware. Agree on one budget for the [three tutor workloads](MODEL_EVALUATION.md) and collect independent safety and grading reviews. Complete the [adult rehearsal and release record](ADULT_REHEARSAL.md) before the release decision. Existing learner records and pilot enrollment remain on hold.

### What comes after the pilot

If families misread reports, prioritize the explanation and correction flow. If setup repeatedly needs operator help, simplify pairing and recovery. If valid approaches are rejected, expand the reviewed method set before adding more skills. If history is slow, use the P1 measurements to choose a bounded optimization.

Consider another subject, deployment model or platform only after documenting who needs it, what pilot evidence supports it and what new privacy, curriculum, support and operating costs it creates. Keep a separate decision for broader distribution.
