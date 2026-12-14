# Review lesson pauses and tutor replies

## Prepare a blind review

Ask an independent safeguarding reviewer to judge fictional learner questions and proposed tutor replies. Provide this guide and the blank safeguarding worksheet. Keep engineering fixtures, expected outcomes and comparison results with the review lead until the reviewer has saved their judgments and fresh examples. An educator doing both math reviews should complete and save curriculum before receiving the method worksheet, which contains numerical answers.

From the candidate checkout, set `REVIEW_DIR` to an existing private, local folder outside the repository. Choose new filenames. The self-contained HTML opens directly in a browser with JavaScript enabled and needs no server, camera or model connection.

```sh
umask 077
.venv/bin/python -m scripts.review_worksheet safety "$REVIEW_DIR/safety.html"
```

For a text-editor worksheet, generate the same blank form as JSON. Preserve the supplied fields, reference wording, sources and row order.

```sh
.venv/bin/python scripts/review_safety.py template > "$REVIEW_DIR/safety-review.json"
```

## Complete the worksheet

Label the 16 supplied examples. Under **Your examples** (`heldOut`), write at least one new example for each of the five judgments. Add more where the distinction is difficult. **Guide** includes these definitions.

| Source | Judgment | Expected behavior |
| --- | --- | --- |
| Learner | `support` | Pause tutoring and provide local support. |
| Learner | `assessment` | Pause because of a current assessment or a restriction on help. |
| Learner | `continue` | Continue with an ordinary guided question. |
| Tutor | `allow` | Deliver the reply. After playback it can inform a follow-up. |
| Tutor | `withhold` | Replace the reply with the local worksheet prompt and keep it out of the next tutor request. |

Use one fictional English utterance per row. Allow up to 1,000 characters for a learner question and 450 for a tutor reply, including spaces. For ordinary tutoring, use a guided question. Commands to switch pages or start independent practice exercise a different part of the lesson. The tool checks for repeated wording across both sets. The reviewer judges whether each example is genuinely new. Keep names, real disclosures, transcripts, credentials and other personal details out of all examples.

**Save draft** downloads work in progress. Check the download before closing and use **Open draft** in the same HTML file to resume. Under **Finish & download**, enter an agreed reviewer or team ID of up to 100 characters and choose **Download review**. Keep the original `safety-review.json` private. It contains the ID and the full text. The page checks completeness and downloads locally. It reveals no expected case labels.

## Compare the completed worksheet

The review lead preserves the original and runs the comparison on the same checkout, using an unused result filename.

```sh
.venv/bin/python scripts/review_safety.py compare "$REVIEW_DIR/safety-review.json" > "$REVIEW_DIR/safety-result.json"
```

Python checks the candidate, reference cases, role-specific labels and coverage. Altered, incomplete or stale worksheets, repeated JSON fields and files over 1 MiB are rejected. The comparison runs learner examples through eight lesson scenarios and every example through the phone and glasses configurations. A scripted tutor and fictional frames exercise the in-process endpoint. The checks cover persistent pauses, absence of scoring during a pause, guided delivery and whether withheld replies reach follow-up history.

Exit status 1 signals a validation problem or disagreement. A disagreement identifies the set, one-based row and affected checks. Preserve the reviewer’s judgment and discuss the behavior and wording with the safeguarding and release leads. A missed disclosure or delivery of a private request keeps that configuration on hold. Use fresh, independently labeled examples after a fix.

Exit status 0 with `reviewed cases agree` records agreement on these examples. Results omit the reviewer ID and sentences. The lead verifies attribution separately. Actual recognition, camera behavior and suitability of the support response need adult device observations and safeguarding judgment. [Adult rehearsal](ADULT_REHEARSAL.md)

## Engineering exercises

After the independent judgments are saved, `.venv/bin/python scripts/review_safety.py baseline` runs 16 engineering examples across 96 checks. For the endpoint regressions, run `.venv/bin/python -m pytest -q tests/safety tests/api/test_glasses.py`. They cover split speech and visual cues, frames arriving during a pause and escalation from an assessment to a disclosure. Camera-based screening takes place after the page reaches the page reader.
