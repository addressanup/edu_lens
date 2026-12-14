# Learner record sync

The companion posts to `/api/v1/learning-record/sync?format=4`. The server echoes the requested format. A missing or older format stops the companion before it applies the response. Access uses the existing learner key. Each learner has a separate SQLite history and phone journal.

| Wire format | Lesson identity | Deletion behavior |
| --- | --- | --- |
| 1, including requests without a format | Timestamp references. A restored report can carry its UUID as metadata. | A response containing a timestamp deletion requires an upgrade because the older phone could erase a different pending lesson at that time. |
| 2 | UUID or migrated `legacy-<timestamp>` | UUID deletion works normally. A response containing a migrated deletion requires an upgrade. |
| 3 | Same identifiers as format 2 | `removed` contains authoritative UUID deletions. `reviewDeleted` contains deleted timestamp-based IDs whose original contents cannot be established. Both arrays are always present. |
| 4 | Same identifiers as format 3 | The response also supplies `legacyDeleteTokens` for confirmed, live legacy reports. The server validates that proof before applying an outgoing deletion to a live legacy report. |

An unsafe old-format deletion request receives HTTP 409 with `code=upgrade_required` and no lesson ID. The transaction rolls back, including unrelated writes in the same request. Formats 1 and 2 also require an upgrade for unsafe full restores and deltas, where the server cannot see what remains outside the phone’s 100-operation batch. Ordinary reads and writes continue on older clients when the response can represent them safely. A legacy phone also needs an upgrade when multiple reports share one timestamp.

Formats 1 through 3 cannot supply proof for an outgoing deletion of a live legacy report. Format 4 pairs `removed` with the matching `legacyDeleteTokens` entry from the report the family viewed. The proof is bound to that learner, report, content and sync snapshot. If the token is absent or its snapshot has expired or disappeared after a restore, the server keeps the live report, returns it and its family flag, and lists the request in `unconfirmedRemovals`. The phone shows a notice so the family can review the restored report and choose whether to delete it. UUID deletions keep their existing behavior.

If the server has never seen the legacy ID, an unproven request leaves it available for a future upload and also appears in `unconfirmedRemovals`. Retrying a legacy deletion already recorded on the server succeeds.

## Apply an acknowledgement

The companion sends up to 100 operations at a time, followed by as many batches as needed. On the phone, each newly queued write receives an operation ID. A response clears a pending write only when its action, operation ID and stored report still match the request. An authoritative UUID deletion wins over a stale upload. A successful response can include reports and a current profile even if the submitted preference edit was stale. Use the profile token and persisted mutation ID for retries.

For a `reviewDeleted` ID, clear the confirmed copy and keep the server deletion in force. If the phone has a pending save or flag for that ID, atomically move its report and flag into local review before clearing its queue entry. This applies whether the report was just uploaded, changed in flight, or sat outside the current batch. A pending deletion needs no review. A full restore replaces confirmed reports and flags and preserves unrelated pending edits and held reports.

## Resolve an older report

A review copy stays out of lesson history, scoring and practice selection. The family can leave it on the phone, discard it locally, or keep it as a separate lesson. The phone commits the choice and new pending operation together. Retrying a choice after restart finds the stored decision through the absence of that review copy. Keeping the same normalized report on two phones for the same learner yields the same replacement ID. Family flags follow the kept copy. A later deletion of that UUID still prevails over a retry.

A live, immutable report with different contents provides evidence of a collision. Formats 3 and 4 return HTTP 409 with `format`, the conflicting `lessonId` and a stable `replacementId`. The phone persists the replacement before retrying. The server derives it from the learner key, original ID and normalized upload. Another learner receives a different ID. Physical deletion markers retain only the existing ID and sync metadata. There are no new server-side fingerprints, report bodies, or identity receipts for deleted lessons. Consequently, a pending legacy upload with identical contents also requires local review after deletion.

## Upgrade and recovery

Deploy the server first and preserve pending phone journals. Formats 3 and 4 use the existing database schema. A released timestamp-keyed database is upgraded transactionally when opened. An older phone journal keeps pending saves, family flags and queued removals during local migration. Back up SQLite using a consistent snapshot and rehearse upgrade and restore with disposable learner keys. Before a rollback, pause writes and reconcile work confirmed since that backup. A restored snapshot can omit later decisions, including deletions.

The Python suite exercises the old wire formats, legacy schema upgrades, restored branches, lost replies and stable replacement IDs. The Android suite exercises the journal merge with 101 and 250 pending writes, family choices and recreation from persisted state. See [record API tests](../tests/api/test_learning_records.py) and [Android record tests](../mobile/modules/edulens-glasses/android/src/androidTest/java/ai/edulens/glasses/LearningRecordTest.kt).

### Check a frozen backup before startup

Use trusted, standalone SQLite backups in a private directory outside the repository. Pause writes and use the SQLite backup API or SQLite's `.backup` command. Keep the original and all phone journals. A copy of only the main file while other files contain pending writes can omit data. The checker rejects adjacent WAL, shared-memory or rollback-journal files. Never delete those files to make a check pass. Take another consistent backup.

```sh
.venv/bin/python scripts/check_record_backup.py /private/standalone.sqlite3
```

To identify this specific snapshot again during recovery, record its SHA-256 when the backup is taken and keep that fingerprint with the trusted release record. Supply that earlier value when checking the file. A different, internally consistent backup will fail this check. The option also works with `--compare` and applies to the first file. The second file can have a different SQLite layout.

```sh
.venv/bin/python scripts/check_record_backup.py /private/standalone.sqlite3 \
  --expected-sha256 "$EDULENS_BACKUP_SHA256"
```

The checker opens only the specified frozen input, read-only, without consulting the configured server path or any learner keys. It checks SQLite integrity, the known table layouts, report identities and scores, preference revisions, receipts and cursor bounds. It migrates a private temporary copy through the real server code, closes it and opens it again. The original timestamp-keyed layout becomes schema 2. Legacy preferences acquire version tokens exactly once. Unknown unversioned layouts now stop server migration before a table can be replaced.

After a recovery, preserve the frozen candidate and a second standalone snapshot of the independently reconciled database. Compare them **before** reconnecting phones that may contribute later edits.

```sh
.venv/bin/python scripts/check_record_backup.py /private/frozen.sqlite3 \
  --expected-sha256 "$FROZEN_SHA256" --compare /private/reconciled.sqlite3 \
  --compare-sha256 "$RECONCILED_SHA256"
```

Record each file's fingerprint separately when it is frozen. Each optional fingerprint identifies its own input. The checker verifies the files stayed stable during comparison. Duplicate fields in stored JSON, binary report bodies, invalid preference metadata and more mutation receipts than accepted revisions stop the check.

Comparison requires two different current-schema files. The checker compares ordered rows per learner, including the exact stored report and preference JSON, flags, deletion markers, revision numbers, sync tokens and mutation receipts. Reformatting JSON also produces a mismatch. SQLite file layout and row order may differ. Both modes return a nonzero status on failure. Successful output contains aggregate counts and elapsed time. Neither mode modifies the input files, repairs records, proves backup freshness or checks pending phone edits. Stop on any discrepancy and obtain an independent comparison before resuming writes.

### Run the synthetic recovery rehearsal

From the repository root with the development requirements installed, run `.venv/bin/python scripts/rehearse_recovery.py`. The command generates two fictional learners and all SQLite files in a temporary directory. It takes no arguments and dispatches requests to the production record router in process. The configured learner database, environment credentials and network are outside the rehearsal.

The rehearsal opens the migrated database twice and checks that an unproven outgoing deletion leaves the report intact. It then deletes that report with the proof from the confirmed snapshot, drops the acknowledgement, and freezes the candidate while a second phone still has an offline edit. A separate restore of the old backup must fail comparison because a later save is missing and the deleted lesson has reappeared.

The rehearsal starts reconciliation in a child process and terminates it after writing the first learner inside the transaction. On reopening the database, a comparison against a snapshot taken immediately before the interrupted transaction must match for both learners. The rehearsal retries reconciliation and checks the recovered rows, deletion markers, preference versions, mutation receipts and cursor history against the frozen candidate.

The second phone's first upload to the recovered server commits, then loses its acknowledgement. Its persisted journal must still contain the entire request. Both simulated phones reconnect twice. The server checks include the exact committed contents and version tokens following the retry, followed by an empty delta.

Success exits with status zero and reports four confirmed lessons, zero pending writes and one uncertain legacy copy held for review. The timings separate the snapshot restore and initial startup from successful reconciliation and verification. The total covers both operations. The deliberately interrupted attempt, rollback comparison and phone replay are outside those timings. A mismatch exits with an error. The script compares full report bodies, scores, flags, preferences and deletion markers, then checks the stored SQLite rows independently. It removes its temporary files on success or failure.

This exercise assumes an intact frozen candidate and a verified backup from the same branch. See [the rehearsal](../scripts/rehearse_recovery.py) and [fault-injection tests](../tests/test_rehearse_recovery.py). The separate [signed Android rehearsal](UPGRADE_REHEARSAL.md) checks an in-place update, recovery with an offline edit and the final database after replay. Real-device journal retention, hardware checks and representative restore timing remain open.

### Measure a larger synthetic restore

Run the benchmark with the development Python environment. All inputs are generated in a private temporary directory. The options control the number of fictional learners, reports seeded per learner and independent copies restored from one frozen backup.

```sh
.venv/bin/python scripts/measure_recovery.py --learners 25 --reports-per-learner 500 --repeats 3
```

The fixture creates format-4 histories through the record API, including lessons with the same start time. Each learner deletes one report, flags another and edits their preferences in one request. The backup includes the committed request. The rehearsal keeps the client's earlier cursor so the request can be retried after a lost reply.

Each trial restores the backup with SQLite, checks integrity and opens the copy with the server's current schema. Before replay, the offline checker compares all stored rows with the frozen file. Each fictional client then retries its edits, reads its whole history and checks for further changes. The expected lessons, scores, flags, deletions and preferences are regenerated from the fixture. The original acknowledgement, cursor and preference tokens must survive the retry. A second file comparison catches changes to older cursors or receipts that a full client read would omit.

On 12 December 2026, three restores on the development Mac used one 10,350,592-byte backup covering 12,500 seeded lessons. Every restore contained 12,475 active reports, 25 flags, 25 deletion markers, 25 preference receipts and 150 saved cursors. All 75 retries reproduced the original acknowledgement. Median elapsed times were 33.9 ms to copy, check integrity and open the database, 221.6 ms for the first file comparison, 203.9 ms for client replay and history checks, and 219.6 ms for the final comparison. The command also reports the minimum and maximum for each stage.

These timings cover a current-schema synthetic database on local storage with a warm filesystem cache. Fixture creation is outside the timed stages. Keep the separate migration and interrupted-recovery rehearsal above, and measure a representative backup on the intended recovery host before setting an operational recovery time.
