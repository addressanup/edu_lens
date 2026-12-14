# Physical phone measurements for an adult rehearsal

Use this check to attach phone measurements to one adult rehearsal on a physical Android phone. It supports the distribution-signed companion with phone and glasses modes, and the separate, locally signed phone-only rehearsal app. An adult operates the app using fictional material. Follow the [adult rehearsal instructions](ADULT_REHEARSAL.md) for the observed activity and the release decision. A successful command means the identified build produced readable phone measurements during this run. Glasses capture, audio routing, stopping a lesson and accessibility each need direct observation.

From the repository root, use a host with Python 3.11 or newer, Android SDK build tools and platform tools. Set `ANDROID_HOME` or put `adb`, `aapt2` and `apksigner` on your path. Connect an Android 10 or newer phone by USB and authorize this computer. Use a handset with a single Android user and no extra profiles. Set `PHONE_SERIAL` to this phone's USB serial.

Install the candidate as a single APK for the current user. Open that specific app, then have the adult begin the activity. Both commands write to a private folder you create beforehand. Choose a fresh filename for each capture. The example subshells use `set -C` so reusing a filename stops the command before it can overwrite an earlier capture.

### Distribution companion with glasses support

Set the expected `MWDAT_APPLICATION_ID` and `MWDAT_CLIENT_TOKEN` privately. Set `EDULENS_RELEASE_CERT_SHA256` to a trusted release certificate SHA-256 fingerprint obtained from the release owner. This is the default mode. It checks the release manifest, authorized signing identity and packaged Meta integration for `ai.edulens.student`. The APK file digest is calculated separately.

```sh
(
  set -C
  .venv/bin/python scripts/android_device_check.py /path/to/distribution-candidate.apk \
    --serial "$PHONE_SERIAL" --expected-sha256 "$EDULENS_RELEASE_CERT_SHA256" \
    --seconds 30 > /path/to/private-rehearsal/distribution-session-01.json
)
```

### Local phone-only rehearsal

Select the [separate rehearsal APK](../mobile/README.md#phone-only-rehearsal) built for `ai.edulens.student.phone`. This mode verifies the local APK's Android signature, compares its version with the source checkout and checks that its packaged permissions, manifest, resources and compiled code meet the phone-only requirements. Use the locally built APK that you trust. The report labels this scope `phone-only-local` and leaves `signerSha256` as `null`. The local signature establishes APK integrity. Release signing and the glasses workflow require a distribution run.

```sh
(
  set -C
  .venv/bin/python scripts/android_device_check.py /path/to/phone-only-rehearsal.apk \
    --serial "$PHONE_SERIAL" --phone-only \
    --seconds 30 > /path/to/private-rehearsal/phone-only-session-01.json
)
```

Keep the activity running through the end of the command. The default observation is 30 seconds. Choose an interval from 1 second to 24 hours. A zero exit status and a complete JSON object identify a successful run. An interrupted run or failed check returns a nonzero status and produces no JSON. Shell redirection may create an empty file in that case. Record the fictional scenario, phone or glasses mode, audio route and visible symptoms in the adult rehearsal notes so a reviewer can interpret the numbers.

Both modes verify the local file before contacting the phone. At the beginning and end, the command checks that the selected phone is fully booted, connected by USB and authorized. It requires a single Android user so process readings belong to the selected profile. It checks the installed version and compares the SHA-256 of the installed APK with the verified file.

Wireless ADB, emulator targets, split installs, simulated battery readings, missing system fields and ambiguous data fail the check. The USB and Android properties help select the physical device. The adult must also confirm the handset in front of them. Some host USB backends and vendor Android builds omit a required diagnostic and cannot supply this evidence.

The report records the selected package, scope, model label, Android API level, processor architecture, app version and APK digest. The `dual-mode-distribution` scope also records the verified release certificate fingerprint. Its before and after readings include charge percentage, charging state, battery temperature in degrees Celsius and app memory in KiB. Android divides shared memory among the processes using it when it calculates proportional set size (PSS). Battery temperature is the reported battery sensor value. Charge movement depends on the USB power source, load and measurement interval.

Format 2 assigns a random capture ID and the UTC start time of the measurement interval. The command samples approximately every five seconds, spacing readings farther apart for longer runs to keep at most 61 samples including both endpoints. It records the actual sample count and the largest observed app PSS in KiB. Slow system reads can skip intermediate samples. A brief peak between readings can be missed. It checks process and frame counter continuity between successive samples.

The frame totals are the changes in Android's rendered and janky frame counters for the companion's main process. The janky percentage uses frames rendered during the interval. It is `null` when the screen rendered zero frames. A process restart, a reset to the frame counters or an inconsistent delta invalidates the run. The elapsed time includes the second series of diagnostic reads. The readings are sequential and each measures a slightly different time window.

The command reads device properties and selected system counters. The operator controls installation and app interaction. The command does not read lesson contents, logs, camera images, audio, account details or enrollment records. Reports and error messages omit the USB serial, process IDs, storage paths, raw diagnostic output and Meta settings. Physical power draw, model latency, token cost and end-to-end audio or camera quality require separate evidence.

## Compare repeated trials

For [P1](MASTER_PLAN.md#measure-device-behavior-and-scale), agree on one task, one physical setup and the limits before measuring. Use the same phone, OS, glasses, audio route, permission state, network, fictional pages, starting records and sequence of actions on both builds. Use a private directory and keep a separate log of failed attempts and operator observations. A matching model label cannot distinguish two handsets. The operator checks the actual devices, server revision, configuration and task.

Save a plan such as this in `protocol.json`. Replace the setup with the agreed instructions. Exclude personal data, serial numbers, learner keys and records. Agree on a peak app memory limit in KiB and a maximum percentage of janky frames when those measures apply. Each null limit leaves that measure unassessed. The example sets no budgets.

```json
{
  "mode": "phone",
  "task": "interruption",
  "seconds": 30,
  "repetitions": 3,
  "accessibility": "standard",
  "audioRoute": "speaker",
  "connection": "usb",
  "setup": "Same test handset, speaker, normal text, camera allowed, microphone denied, USB loopback, empty guest history. Type ratio example and interrupt its first reply by typing yes. End after the observation.",
  "maxPeakAppPssKiB": null,
  "maxJankyPercent": null
}
```

Choose `phone` or `glasses`. The tasks are `lesson`, `interruption`, `background`, `permission`, `spoken-pause`, `page-pause`, `standby`, `disconnect`, `worksheet-switch` and `history`. For standby allow enough time to observe expiry after five idle minutes. Keep a separate plan for each task. Use 3 to 100 repetitions per build. Freeze the file before the first run. The capture records its SHA-256 and omits the private setup text.

For the [adult rehearsal packet](ADULT_REHEARSAL.md), also record the following settings in each task's protocol before capture.

| Protocol field | Values for this rehearsal |
| --- | --- |
| `accessibility` | `standard`, `large-text`, `talkback` or `talkback-large-text`. Set the handset accordingly. |
| `audioRoute` | `silent` for text only, `speaker`, `headphones` or `glasses`. Observe which output actually played the reply. The glasses worksheet uses the glasses route. |
| `connection` | `usb` or `local-network` describes the lesson connection. The measurement command still requires an authorized USB debugging connection to the phone. |

Keep one private `device/` directory per configuration with `lesson/`, `interruption/` and `history/` subdirectories. Include every additional task you measured. Each task needs its original `protocol.json`, a `baseline/` capture directory and a `candidate/` capture directory. Agree on at least one applicable performance limit per task for a decision. Run the tasks at separate times and retain both batches. The packet checks the build, device description, settings and budgets across tasks, rejecting repeated captures, overlapping intervals and measurements dated in the future.

Older protocols still support their original physical comparisons. Adding settings changes the protocol fingerprint. To supply the settings for a new adult packet, freeze a new protocol and collect new observations. A matching phone-only batch can support its local adult rehearsal. The distribution comparison uses the intended signer and distribution APK.

Use the same format 2 measurement script and project dependencies for both builds. Prepare separate empty directories for the baseline and candidate. Use the corresponding APK and server for each. Set `SERVER_REVISION` to the full 40-character lowercase Git hash of the clean server checkout actually running, and `TRIALS` to the private directory containing the plan and both subdirectories. For example, capture one run with the phone-only APK as follows.

```sh
(
  set -C
  .venv/bin/python scripts/android_device_check.py "$APK" --phone-only \
    --serial "$PHONE_SERIAL" --seconds 30 --protocol "$TRIALS/protocol.json" \
    --server-revision "$SERVER_REVISION" > "$TRIALS/baseline/01.json"
)
```

For a distribution run use the certificate and integration settings above in place of `--phone-only`. Keep each run in its own file. Repeat the activity with a fresh numbered filename for every run, then measure the candidate in `candidate/`. Use only capture JSON files in each directory. An interrupted, extra or unreadable file blocks comparison. Preserve a failed batch and repeat the whole batch in a new directory after resolving the cause.

```sh
.venv/bin/python -m scripts.compare_device_trials --protocol "$TRIALS/protocol.json" \
  --baseline "$TRIALS/baseline" --candidate "$TRIALS/candidate"
```

The [comparison](../scripts/compare_device_trials.py) checks timestamps, unique run IDs, workload, device configuration, signer and build consistency. Each batch must use one APK and server revision. At least one must change between batches. Timestamps come from the host, so keep its clock stable. Treat captures as operator-supplied evidence. The comparison cannot authenticate edited files, identify the live server independently or confirm that the requested activity occurred.

The summary includes ranges and medians, pooled frame counts, the change in median peak memory and the number of individual misses. Each candidate run must meet each configured limit. A recorded excess returns `exceeded`. Missing samples for a memory limit or a run with zero rendered frames for a frame limit in either batch returns `incomplete` unless an excess was observed. Both exit nonzero. `within` covers configured limits only. `unbudgeted` means neither was supplied. No summary grants pilot approval. Check camera shutdown, permission behavior, speech and report correctness separately with the observer.
