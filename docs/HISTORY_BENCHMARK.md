# Server-side history sync rehearsal

On 12 December 2026, a 2,500-report restore using the new phone’s format 4 returned 874,986 bytes. An unchanged sync returned 238 bytes. The corresponding format-3 responses were 874,937 and 189 bytes. All 30 trials restored the expected report contents and identities, kept the family flag on its intended report, and applied an offline save exactly once after its acknowledgement was lost.

## Sixth phase response encoding

The server already has ordinary JSON values after it reads the record. The earlier response path walked each field again before encoding. On a 2,500-report fixture that path took 45.65 ms median over eleven in-process encodings. Direct encoding took 4.35 ms. The sync endpoint now performs the final encoding in its request worker.

Two production servers then served identical committed copies of the synthetic database over loopback. Each used the same Python environment, one warm-up per history size and one persistent HTTP connection. Twelve further format-4 requests per server and size alternated which server went first. The timer stopped when the complete body arrived. The client compared every body byte for byte with its counterpart and checked each report against the fixture.

| Reports | Body bytes | Earlier server, median ms (range) | Updated server, median ms (range) |
| ---: | ---: | ---: | ---: |
| 100 | 35,225 | 3.65 (3.34–3.81) | 1.84 (1.75–2.10) |
| 1,000 | 350,136 | 22.76 (21.86–29.68) | 6.80 (6.13–7.60) |
| 2,500 | 874,986 | 55.74 (53.67–63.31) | 15.58 (14.52–24.94) |

These times cover warm processes on one development Mac. The change reduced this host's median time for a 2,500-report restore by 72%. The Android measurements cover rendering and scrolling separately. [Android history measurements](ANDROID_HISTORY.md)

### A restore while another phone flags a report

The benchmark holds a SQLite writer reservation while issuing two HTTP requests together. One requests the full history. The second flags the report saved during the lost-reply check. After the first client receives and decodes the complete restore, the harness releases its reservation. The full restore must match the earlier cursor and token. The write must advance the cursor once, and a delta from the restored phone must recover exactly the committed flag and its token. Five trials at each size use freshly seeded copies for formats 3 and 4.

The benchmark app reports when the competing request entered and returned from SQLite's writer reservation call. The server and client use the same host monotonic clock. The trial requires that the call started before the client released its writer lock and returned after release began. A late writer fails the trial even if its flag and final cursor match. The output includes the observed overlap in milliseconds. The commit time includes disk work and any wait at commit. Whole-request times also include scheduling and loopback transport. A deployment with different storage, scheduling or reader behavior can see different waits.

| Format | Seeded reports | Restore receive, ms | Competing flag receive, ms | Writer reservation, ms (range) | Commit, ms |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 3 | 100 | 3.86 | 6.92 | 3.65 (1.52–7.55) | 0.32 |
| 3 | 1,000 | 8.67 | 14.39 | 9.93 (9.81–12.66) | 0.34 |
| 3 | 2,500 | 22.16 | 29.51 | 24.07 (22.01–43.29) | 0.36 |
| 4 | 100 | 3.65 | 7.52 | 3.84 (1.52–4.58) | 0.43 |
| 4 | 1,000 | 7.80 | 12.76 | 9.95 (8.99–11.54) | 0.34 |
| 4 | 2,500 | 16.52 | 27.61 | 24.48 (22.21–26.66) | 0.42 |

The table gives medians over five trials. Each concurrent restore includes the one additional pending report saved during the retry check. Across the six groups, ordinary single-flag requests acquired the writer reservation in 0.007–0.008 ms median. All 30 concurrent snapshots, retries and integrity checks passed. The smallest measured overlap between the flag request and the held reservation was 1.12 ms. In six separate trials where the writer stayed locked past its timeout, the server returned 503 in 5.26–5.32 seconds and preserved the prior cursor.

## Earlier local results

Each row summarizes five trials. Times are milliseconds, shown as median (minimum–maximum). The body size was identical in all five trials of each operation, so its median, minimum and maximum are equal.

### Current phone protocol (format 4)

| Reports | Sync request | Response body, bytes | Full body received, ms | JSON decoded, ms |
| ---: | --- | ---: | ---: | ---: |
| 100 | Full restore | 35,225 | 24.04 (13.22–38.59) | 24.29 (13.57–38.94) |
| 100 | Unchanged | 237 | 3.15 (2.40–4.07) | 3.18 (2.42–6.16) |
| 100 | Flag one report | 626 | 3.90 (3.66–4.96) | 3.93 (3.70–4.98) |
| 1,000 | Full restore | 350,136 | 30.64 (30.24–42.28) | 32.54 (32.05–44.92) |
| 1,000 | Unchanged | 238 | 1.64 (1.49–2.14) | 1.66 (1.50–2.15) |
| 1,000 | Flag one report | 653 | 2.34 (1.70–3.10) | 2.36 (1.71–3.12) |
| 2,500 | Full restore | 874,986 | 63.41 (61.96–64.02) | 68.04 (66.45–70.27) |
| 2,500 | Unchanged | 238 | 1.60 (1.53–1.88) | 1.61 (1.54–1.89) |
| 2,500 | Flag one report | 627 | 1.72 (1.57–1.74) | 1.73 (1.59–1.75) |

### Previous phone protocol (format 3)

| Reports | Sync request | Response body, bytes | Full body received, ms | JSON decoded, ms |
| ---: | --- | ---: | ---: | ---: |
| 100 | Full restore | 35,176 | 41.15 (16.71–59.55) | 41.66 (17.05–60.17) |
| 100 | Unchanged | 188 | 3.44 (2.09–6.53) | 3.46 (2.10–6.57) |
| 100 | Flag one report | 577 | 6.93 (2.83–12.75) | 6.96 (2.85–12.80) |
| 1,000 | Full restore | 350,087 | 89.47 (70.66–175.15) | 92.96 (74.58–180.52) |
| 1,000 | Unchanged | 189 | 7.15 (4.38–63.70) | 7.18 (4.40–63.74) |
| 1,000 | Flag one report | 604 | 9.75 (5.67–46.79) | 9.78 (5.70–46.84) |
| 2,500 | Full restore | 874,937 | 62.74 (61.44–132.35) | 67.29 (66.72–144.73) |
| 2,500 | Unchanged | 189 | 1.65 (1.60–5.52) | 1.66 (1.61–5.54) |
| 2,500 | Flag one report | 578 | 2.22 (1.71–4.22) | 2.23 (1.72–4.25) |

The host was an ARM64 Mac running macOS 27.0.1, Python 3.12.13 and SQLite 3.54.1. Other development work ran concurrently, and the format-3 1,000-report run illustrates the timing variability. The two protocol runs took place at different host loads. The byte counts are reproducible for this fixture. Use a controlled host when setting latency budgets.

## Reproduce

From the repository root with the pinned development dependencies installed, run the benchmark below. It prints aggregate JSON. It generates temporary databases and learner keys, starts the production record router on an OS-assigned loopback port, and disables dotenv and model credentials in the server. It accepts no database filename, learner key or remote endpoint. [Benchmark script](../scripts/measure_history.py)

```sh
.venv/bin/python scripts/measure_history.py --repeats 5 --format 4
.venv/bin/python scripts/measure_history.py --repeats 5 --format 3
```

Half the synthetic lessons use the phone stand and half use glasses. Each contains one independent attempt, its final check, the source and reply counts. Pairs share a start time and have different permanent UUIDs. Format 4 adds fields for protected deletions. They are empty for these UUID-only histories and increase each measured response by 49 bytes. Histories with migrated, timestamp-based IDs also carry deletion receipts and can produce larger responses. The script seeds SQLite through sync requests in batches of up to 100. Each timed trial starts a separate server on a committed copy and requests a full restore without a cursor. The OS may still cache database pages. Subsequent requests reuse the connection and the returned cursor and token. The small write flags the middle report.

Receive time includes local HTTP, server processing and receipt of the full response. Decode time also includes parsing the body with the Python client. Body sizes exclude HTTP headers. Seeding, starting the server, inspecting results and checking database integrity are outside those timings. [Server sync route](../src/api/learning_records.py)

## Failed writes and interrupted restores

Once per protocol and history size, a second SQLite connection held a write lock throughout an attempted offline save. In format 4 the endpoint returned HTTP 503 after 5.20, 5.20 and 5.17 seconds for the three sizes. In format 3 the times were 5.31 seconds (100 reports), 5.40 seconds (1,000) and 5.19 seconds (2,500). The failed write left the cursor unchanged. These are deliberately blocked writes, measured separately from ordinary updates.

In each of the 30 trials, the client submitted one pending report during a full restore, read only the first 128 bytes of the response, and discarded it. The retry sent the same pending report again. The script compared the entire final ordered history with the fixture, including every ID, field and flag. The cursor advanced once, the next delta was empty, and SQLite's integrity check passed. [Regression tests](../tests/test_measure_history.py)

## Device measurements still needed

The emulator trials cover opening history, reaching a usable report, memory, scrolling and interrupted restore at the same three sizes. Repeat the corresponding tasks on the proposed handset before setting budgets or changing the storage design. [Android history evidence](ANDROID_HISTORY.md) and [physical phone measurements](DEVICE_CHECK.md)
