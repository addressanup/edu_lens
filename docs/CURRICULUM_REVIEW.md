# Review the independent practice questions

Ask an educator to solve 15 published questions and two proposed questions, then compare 22 pairs across five skills. Collect the educator’s completed curriculum file before giving them the method worksheet, which shows the numerical answers. Keep engineering results and comparison output with the review lead until the independent judgments are saved.

## Prepare the worksheet

From the candidate checkout, set `REVIEW_DIR` to an existing private, local folder outside the repository. Choose fresh filenames. The HTML file contains only the curriculum prompts and rubric. It opens directly in a browser with JavaScript enabled and needs no server, account or network connection.

```sh
umask 077
.venv/bin/python -m scripts.review_worksheet curriculum "$REVIEW_DIR/curriculum.html"
```

For a reviewer who works in a text editor, generate the same blank worksheet as JSON. Edit its answers, relationships and reviewer ID. Preserve the original fields, wording, IDs and row order.

```sh
.venv/bin/python scripts/review_curriculum.py template > "$REVIEW_DIR/curriculum-review.json"
```

## Complete the worksheet

In each skill section, read the spoken question and displayed expression. Enter a whole number from −999 to 999, or select **Revise** if the question is ambiguous, the two versions disagree, or the item needs a change. Keep any notes separately under the item ID.

Consider each pair in both directions. Select **Similar form** (`parallel`) when the same method applies in a similar setting, **Different form** (`different`) when the skill is used in a different setting or mathematical form, or **Needs revision** (`revise`) when the comparison is unclear or depends on direction.

**Guide** contains the judgment definitions. **Save draft** downloads current work. Check the download before closing, then use **Open draft** in the same HTML file to resume. The page keeps edits in memory. Under **Finish & download**, enter the agreed reviewer or team ID and choose **Download review**. Keep the completed `curriculum-review.json` in the private folder. It contains the ID and all judgments. Preserve that original before opening the [method review](METHOD_REVIEW.md).

## Compare the completed worksheet

The review lead runs the comparison from the same checkout, using the actual downloaded file and an unused result filename.

```sh
.venv/bin/python scripts/review_curriculum.py compare "$REVIEW_DIR/curriculum-review.json" > "$REVIEW_DIR/curriculum-result.json"
```

The browser checks completeness. Python checks the answers against both the catalog and the tutor’s numeric scorer, and checks pair relationships in both directions. It rejects changed fixed fields, stale or incomplete worksheets, repeated JSON fields and files over 1 MiB. A disagreement exits with status 1 and identifies the item or pair. Keep the original judgment, have the educator and learning lead examine the wording and scorer, and collect a fresh review if the candidate changes.

Exit status 0 with `reviewed cases agree` records agreement on the submitted cases. The result carries candidate and worksheet digests. The lead verifies reviewer attribution separately. Publication of the two proposals and evidence that learners can transfer the skill each need their own decision or study. After independent review, engineers can run `.venv/bin/python scripts/review_curriculum.py baseline` against their fixed answers.
