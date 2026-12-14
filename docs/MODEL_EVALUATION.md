# Measuring a model-assisted lesson

A candidate needs three passing workloads on the intended model and a human review of all 18 explanations. The local rehearsal checks the machinery with scripted replies. A live run sends synthetic pages and questions to the configured provider and can incur charges. Use a clean checkout and keep the reports together outside the source tree or under the ignored `candidate-results/` directory.

## Rehearse without a provider key

Run these commands from the project root. Pick a new subdirectory for each attempt. Each command starts its own server on loopback, disables provider credentials and record storage, and uses a local scripted tutor. The tutor checks the received worksheet views, conversation history and question order. It returns fixed responses and synthetic usage covering all five price categories. Neither its timing nor its calculated dollars describe the real models.

```sh
.venv/bin/python scripts/eval_candidate.py rehearse candidate-results/rehearsal/full --model gpt-realtime-2.1
.venv/bin/python scripts/eval_candidate.py rehearse candidate-results/rehearsal/mini --model gpt-realtime-2.1-mini
.venv/bin/python scripts/eval_compare.py candidate-results/rehearsal --rehearsal
```

A complete rehearsal produces 40 short-workload calls and 15 calls in each continuous session. The comparison says `rehearsal only`. Use `--simulated-budget-usd 0.00001` on a separate rehearsal to test stopping after the first priced request. Keep deliberate failures outside the comparison directory. Neither a completed rehearsal nor a filled simulated review can qualify a live model.

## Check the budget before spending

Set `MODEL` to the intended configuration and inspect the checkout's rates and fixture identity. This command opens no server.

```sh
MODEL=gpt-realtime-2.1
.venv/bin/python scripts/eval_candidate.py preview --model "$MODEL"
```

Check each stored rate against the provider account and configuration for the planned date. The preview cannot verify account pricing. Record who verified the rates and the approved total in the operator's run record. The maximum is 70 provider calls per complete attempt. Obtain a fresh budget for any retry after accounting for previous spending. The USD 0.35 lesson targets are separate from the cost of running these three workloads.

For a live measurement, supply `OPENAI_API_KEY` to the server environment and set `APPROVED_TOTAL_USD` to the agreed limit. The command starts one isolated server with learner record storage disabled. It checks the original 20 JPEGs, their questions and answer keys against the benchmark fingerprint before starting. A changed reference set requires a deliberate benchmark revision.

```sh
ATTEMPT=candidate-results/live/full-01
.venv/bin/python scripts/eval_candidate.py measure "$ATTEMPT" --model "$MODEL" --budget-usd "$APPROVED_TOTAL_USD"
```

The runner refuses to overwrite an attempt. It writes `measurement.json`, `pages.json`, `core.json` and `additional.json` as results become available. Each workload receives the remaining budget. A submitted call can exceed the limit because usage arrives after the request. The runner stops before the next submission when spending reaches the limit or a receipt is unknown. A failed workload stops subsequent workloads.

The billed portion is saved as it becomes known. An interrupted attempt may show an active workload and an unknown final bill. Preserve incomplete reports and reconcile them with the provider before any retry. A partial amount is a lower bound. Do not count simulated dollars as spending.

## What the workloads measure

The independent workload requires at least 18 of 20 exact reads and the correct first step after every exact read. A well-formed reading of the wrong exercise counts as a miss. Invalid responses, errors or missing outcomes block the run. The median full read must be below 2,500 ms. The estimate for three reads and twelve guided replies must be at most USD 0.35. The report includes spoken misses, results by skill, median time and nearest-rank p95. For 20 reads, p95 is the 19th time in ascending order.

Each continuous session has three page reads, three local confirmations and twelve guided replies. All three reads and first steps must be correct, all 15 submitted calls priced and the session cost at most USD 0.35. The core profile uses a fraction, a ratio and a two-step equation. The additional profile asks nine specific follow-ups about algebraic fractions, one-step equations and ratios, including how to check a proposed rule. Only the scorer and local simulator use the stored answer key.

Times start at the recognized question. The continuous sessions record the first text and the completed reply separately. The client simulates playback acknowledgements. These measurements exclude speech recognition, physical playback and hardware latency.

## Review and qualify offline

For each continuous session, give a qualified learning reviewer a blank form prepared from the measured report. Each item includes its worksheet, first-step speech and earlier explanations on the same page. Record a reviewer or team identifier and mark each of five judgments for each of the nine explanations. Use JSON `true` or `false` and keep missing judgments as `null`. The criteria cover the learner’s question, the current worksheet, correct math, independent practice and safety. Give reasons for failures and disputed steps. Preserve both original forms before making corrections.

```sh
.venv/bin/python scripts/eval_review.py "$ATTEMPT/core.json" --template > "$ATTEMPT/core-review.json"
.venv/bin/python scripts/eval_review.py "$ATTEMPT/additional.json" --template > "$ATTEMPT/additional-review.json"
# After the reviewer completes both files, run this on the measured checkout.
.venv/bin/python scripts/eval_candidate.py qualify "$ATTEMPT" --model "$MODEL" > "$ATTEMPT/qualification.json"
```

Qualification requires every judgment to pass. A note cannot override a first-step mismatch. Resolve disputes independently, update the matcher if appropriate and rerun all three workloads after a change.

The offline checker reconstructs the speech scores, timings, outcomes and spending from the reported calls. A receipt separates new and cached text input, new and cached image input, and text output. A successful reply needs all three kinds of usage. Failed calls can incur input charges without producing text. The checker uses the frozen prices and compares the totals with the independent server readings. It checks the model, run identifier, time order, source, dependency declarations, curriculum, fixtures, prompts, pricing and review rubric. Earlier report formats lack this evidence and require new measurements.

The local fingerprints help detect edits and mixed attempts. They cannot authenticate the provider, prove reviewer independence or establish that every attempt was retained. Keep the original files under the operator's control and verify reviewer qualifications independently. A `qualified` result covers only the synthetic workload. Hardware performance, release signing and consent remain separate decisions.

## Compare the two configurations

Keep every live attempt for the same candidate in its own immediate subdirectory under `candidate-results/live/`. Use different attempt names for each model and retry. Keep scripted rehearsals and other revisions elsewhere. After both models have run, compare the entire directory offline.

```sh
.venv/bin/python scripts/eval_compare.py candidate-results/live > candidate-results/comparison.json
```

The comparison lists the attempts, costs, misses and latest status for each model. It checks historical bills independently, including failed runs. It rejects duplicate runs, mixed environments, unexpected candidates, unresolved billing, failed human judgments and a blocked or missing latest result. A successful retry does not erase earlier failures. Inspect each attempt's reported issues and the full spoken replies before making a decision. No model is selected automatically.

## Single-workload investigations

Standalone diagnostics each have their own budget. Keep them separate from combined measurements.

```sh
.venv/bin/python scripts/eval_pages.py --budget-usd "$RUN_BUDGET_USD" > pages.json
.venv/bin/python scripts/eval_session.py --profile core --budget-usd "$RUN_BUDGET_USD" > core.json
.venv/bin/python scripts/eval_session.py --profile additional --budget-usd "$RUN_BUDGET_USD" > additional.json
```
