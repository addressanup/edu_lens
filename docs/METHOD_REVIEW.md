# Review independent math explanations

Ask an educator to judge how a fictional learner explained a correct numerical answer. The review checks whether the local tutor preserves the number and whether its feedback gives the learner an appropriate next step. The method worksheet contains numerical answers. Give it to the educator only after they have completed and saved the [curriculum review](CURRICULUM_REVIEW.md).

## Prepare a blind worksheet

From the candidate checkout, set `REVIEW_DIR` to an existing private, local folder outside the repository. Choose new filenames. Give the educator the method HTML file. Keep the engineering labels, comparison output and other reviewers’ judgments private until their original is saved.

```sh
umask 077
.venv/bin/python -m scripts.review_worksheet method "$REVIEW_DIR/method.html"
```

Open the file directly in a browser with JavaScript enabled. The first screen warns that answers are included. Choose **Open method questions** when the curriculum review is complete. The page works offline. For a text-editor worksheet, generate the same version 2 form as JSON. Preserve the supplied fields, wording and row order.

```sh
.venv/bin/python scripts/review_methods.py template > "$REVIEW_DIR/method-review.json"
```

## Judge the explanations

Each of the 15 questions has four supplied explanations. Items 0 and 11 also have eight typed calculations between them. Read each in the context of the question, displayed expression and given answer. Use **Guide** for the rubric.

| Browser choice | JSON judgment | What the tutor should do |
| --- | --- | --- |
| Give credit | `credit` | Accept a sound method, including a valid alternative. |
| Review the method | `review` | Record a specific misconception and finish with method review. |
| Ask for a correction | `correct` | Record the error or contradiction and invite a repair. |
| Ask for clarification | `clarify` | Record uncertainty and ask once for the calculation. |
| Declined to explain | `declined` | Record uncertainty and finish when the learner explicitly declines. |

Write and label at least one fresh fictional explanation per question under **Your own example** (`heldOut`). Across the full set, include credit, review, correction and clarification. Include realistic spoken paraphrases and typed notation. Each explanation can use up to 1,000 characters including spaces. Copies of the 68 supplied cases and repeats of earlier fresh examples are rejected, including common changes to spacing, case and operator spelling. The educator decides whether a paraphrase was genuinely unseen.

Keep real responses and identifying details out of examples. **Save draft** downloads the current entries. Check the download before closing, then use **Open draft** in the same HTML file to continue. Under **Finish & download**, enter the agreed reviewer or team ID and choose **Download review**. Keep `method-review.json` private. It contains the ID and all explanations. The page checks completion and downloads locally. Scoring happens separately.

## Compare a completed worksheet

The review lead preserves the original and runs the comparison on the same checkout using an unused result filename.

```sh
.venv/bin/python scripts/review_methods.py compare "$REVIEW_DIR/method-review.json" > "$REVIEW_DIR/method-result.json"
```

Python validates the supplied text and order, checks for duplicates, and verifies the candidate. It rejects missing labels, repeated JSON fields and files over 1 MiB. Results give separate counts for the reference, notation and fresh sets. A false credit gives credit where the educator expected error or uncertainty. A false misconception records an error where the educator expected credit or uncertainty. Any disagreement, including a missed clarification or a changed numerical result, exits with status 1. Use the item ID and one-based row within that set to find it in the private original.

Keep the judgment and discuss it with the educator and learning lead. If it informs a tutor change, keep the case as a regression and obtain fresh judgments and unseen examples for the revised candidate. `reviewed cases agree` with exit status 0 establishes agreement on the submitted cases. The result omits the reviewer ID and free text. The lead checks attribution and the breadth of the examples separately. Family-report wording and later practice have their own evidence. [Grading plan](MASTER_PLAN.md#grade-the-method-and-the-result)

## Run the engineering baseline

After the independent judgments are saved, `.venv/bin/python scripts/review_methods.py baseline` checks the 60 engineering reference cases. Keep that result separate from the educator’s completed worksheet.
