# Rehearse a packaged Android upgrade

The [three-build rehearsal](VERIFICATION.md#thirteenth-implementation-phase) checks a previous companion, a candidate and a compatible recovery build. It uses a disposable Android emulator and fictional records. Only the inventory command below can target an existing phone. Never clear app data, uninstall a phone with pending edits or try to downgrade its database.

## Inspect an installed companion before choosing a version code

With the intended device connected and authorized for Android debugging, select its serial from `adb devices`. Run from the repository root with the development requirements installed. Set `ANDROID_HOME` to the SDK or put `adb`, `aapt2` and `apksigner` on PATH.

```sh
.venv/bin/python -m scripts.inspect_installed --serial "$ANDROID_SERIAL" --candidate-code 7
```

Here 7 is an example. Omit `--candidate-code` for an inventory alone. The read-only command reports version codes for the current user's companion and separate phone rehearsal. It omits the serial. Only the companion counts for the comparison. A higher code succeeds. An equal code, lower code, absent companion or failed read returns a nonzero status.

Check the codes already assigned in distribution and repeat for each relevant installation. Get the previous standalone APK from the trusted archive. Set `EDULENS_RELEASE_CERT_SHA256` from the independent signing record, then use the exact comparison below. Use a new, private evidence directory outside the repository for each attempt. Keep the original files even when an attempt fails.

```sh
export EDULENS_LOCAL_RUN="$(date +%s)"
export EVIDENCE="$(mktemp -d)"
export PREVIOUS=/private/builds/previous.apk
export CANDIDATE=/private/builds/candidate.apk
export RECOVERY=/private/builds/recovery.apk
.venv/bin/python -m scripts.inspect_installed --serial "$ANDROID_SERIAL" \
  --previous-apk "$PREVIOUS" --candidate-code 7 > "$EVIDENCE/installed.json"
```

The command verifies the certificate and package, reads the installed version and hashes the installed base APK twice. It checks that the Android user and package inventory stayed the same. A split install, unreadable file or mismatch stops the comparison. An exact match identifies the current bytes. Review signer history separately, including any rotation. Stop if the installed version, archive or trusted signer is uncertain.

## Verify the three builds

Follow the [distribution signing guide](../README.md#android-distribution-signing). Use three standalone builds of `ai.edulens.student` for the same emulator architecture, each signed by the expected certificate. Both updates need higher unused version codes. The previous companion needs format 4 sync, offline preferences and report export. This scenario uses the code 6 capabilities of version 1.4.0.

Run each command in the clean checkout corresponding to that APK. Keep the exported run number and absolute paths available across checkouts. Set the intended `MWDAT_APPLICATION_ID` and `MWDAT_CLIENT_TOKEN` through the build environment for the two updates. Keep secrets out of command lines and evidence. If the historical source lacks the reporter, retain the original build record and document any separate verification checkout. An unverifiable build remains open.

Current verification checks the [packaged report data](VERIFICATION.md#curriculum-in-packaged-reports) against the checkout for the APK under inspection. An older APK supplied through `--previous-apk` still needs the same signer and a lower version code. It can have the older curriculum layout. Inspect its own build record separately.

```sh
# Previous checkout
.venv/bin/python -m scripts.verify_android_signer "$PREVIOUS" \
  --report "$EVIDENCE/previous.json"

# Candidate checkout
.venv/bin/python -m scripts.verify_android_signer "$CANDIDATE" --glasses \
  --previous-apk "$PREVIOUS" --report "$EVIDENCE/candidate.json"

# Recovery checkout
.venv/bin/python -m scripts.verify_android_signer "$RECOVERY" --glasses \
  --previous-apk "$CANDIDATE" --report "$EVIDENCE/recovery.json"
```

With `EDULENS_LOCAL_RUN` set, each report identifies the clean checkout used for inspection, its dependency fingerprints, the APK digest, package, version and signing certificate. The two updates identify their predecessor. These are verification records. Keep the build logs and independent provenance needed to establish which source actually produced the binaries.

## Rehearse the in-place upgrade

Switch to a fresh, booted English-language Android emulator with a rear camera and the default Downloads document picker. Check the emulator serial before starting. Work from a clean checkout of the rehearsal tools. The command refuses physical devices, existing companion installs and retained companion data in any profile.

```sh
export ANDROID_SERIAL=emulator-5554
PYTHON_DOTENV_DISABLED=1 OPENAI_API_KEY='' EDULENS_RECORD_DB='' EDULENS_RECORD_KEY_HASHES='' \
  .venv/bin/python -m scripts.packaged_upgrade \
  --previous-apk "$PREVIOUS" --candidate-apk "$CANDIDATE" --recovery-apk "$RECOVERY" \
  --glasses --report "$EVIDENCE/rehearsal.json"
```

The rehearsal copies the verified APKs into a private directory, checks their digests and manifests, and compares both updates' packaged glasses settings with the environment. It checks the actual installed version and bytes after each install. All services run on loopback. The program removes the temporary installation, files and generated learner key and restores prior port forwarding. A shorter [two-build check](VERIFICATION.md#sixth-implementation-phase) can omit the recovery APK. Only the complete three-build run qualifies for the cross-check below.

The previous app restores two timestamp-keyed lessons seeded through format 1 and one lesson with a unique ID. Before edits, a frozen backup is checked through two starts of a temporary migration copy. With record sync offline, the app changes preferences, flags one older lesson, deletes the uniquely identified lesson and completes a typed phone lesson using a built-in example. Its export establishes the exact new ID, counters and duration. The microphone stays denied. The script removes the temporary export.

Four changes must remain pending through an in-place update. A local proxy cuts the first sync reply halfway through its body after the server commits. After a restart, the app must still show all four pending changes. Twice, with a restart before each reconnect, the candidate must return to zero pending edits and the expected preferences. Independent server reads must match the export, both original lessons, one flag, the deletion and one preference revision. Replays must preserve all versions and receipts.

## Recover with one more edit offline

The candidate flags the other older lesson offline. The rehearsal stops the server, freezes the confirmed database and restores the earlier backup separately. The old backup must fail comparison and expose the missing save, resurrected deletion and missing flag. The two histories must share a cursor and token. The script reconciles only this known fixture's changes and preference receipt. It checks every stored row against the frozen candidate before allowing another connection.

The recovery build installs over the candidate with the queued edit intact. The first reply is cut again after commit. Two more restarts and reconnects must preserve the second flag exactly once. The final state is three live lessons, two flags, one deletion, one preference revision and zero pending changes. After shutdown a separate file comparison checks even the earlier sync history and preference receipt against the frozen candidate plus the one expected correction.

## Check the evidence offline

```sh
.venv/bin/python -m scripts.verify_upgrade "$EVIDENCE" --report "$EVIDENCE/upgrade-chain.json"
```

The checker needs the independently trusted certificate fingerprint. It reads the five JSON files, checks both predecessor links, the installed comparison, the three rehearsed digests, both interruptions, the restore and all reconnects. The summary includes the SHA-256 of each input. Any missing or conflicting result stops the check. Retain the reports in trusted storage. Anyone able to replace all the reports can also replace an unsigned summary.

A passing result covers these binaries on the emulator with synthetic data. The restore code handles a single known fixture and must never be used to repair a live database. Follow the [frozen backup guide](RECORD_SYNC.md#check-a-frozen-backup-before-startup) for a separate, independently checked restore. Confirm actual signer history, integration registration, speech and journal retention on the intended hardware and measure a representative recovery before the [release decision](MASTER_PLAN.md#release-decision-record).
