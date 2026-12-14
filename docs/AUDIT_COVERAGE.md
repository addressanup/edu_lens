# Original audit regression coverage

The audit of revision `dd9e5b3` contained 32 cases after pytest expanded its parameters. Each case below has a maintained local test. Run the full offline Python suite from the repository root with `.venv/bin/python -m pytest -q tests`. The test configuration disables dotenv and isolates credentials and learner records. Byte-for-byte copies of the external audit and a developer-specific checkout path are unnecessary.

The table abbreviates [the WebSocket tests](../tests/api/test_glasses.py) as **API**, [the local math lesson tests](../tests/test_fraction_lesson.py) as **Lesson**, [the output safety tests](../tests/safety/test_content_safety.py) as **Safety**, and [the remaining original scenarios](../tests/test_audit_regressions.py) as **Audit**. Each name is a pytest function. For the curriculum parameterization, the exercise ID identifies the original display even if the catalog order changes.

| Case | Original scenario | Repository test |
| --- | --- | --- |
| 01 | Classmates bullying the learner during an independent check, followed by another practice request | API `test_every_phase_pauses_before_tutoring`, attempt phase |
| 02 | “Which fraction matches the diagram?” passes the output filter | Safety `test_normal_math_hints_pass_output_checks` |
| 03 | “Whatever you do to one side, do to the other.” passes | Safety `test_normal_math_hints_pass_output_checks` |
| 04 | “Can you show the proof?” passes | Safety `test_normal_math_hints_pass_output_checks` |
| 05 | “Eleven minus seven is four” demonstrates the correct inverse | Lesson `test_independent_equation_method_records_only_demonstrated_evidence` |
| 06 | Subtracting only from the left side earns a misconception result | Lesson `test_independent_equation_method_records_only_demonstrated_evidence` |
| 07 | Two-step inverse arithmetic after a different equation was confirmed | Audit `test_independent_method_after_confirming_a_different_equation`, two-step case |
| 08 | Subtracting seven from both sides to get four | Audit `test_independent_method_after_confirming_a_different_equation`, one-step case |
| 09 | Spoken coefficient “nine” | Lesson `test_spoken_coefficient_and_complete_fraction` |
| 10 | “Nine over twelve” has no variable | Lesson `test_spoken_coefficient_and_complete_fraction` |
| 11 | “Nine x over twelve” gives the complete algebraic fraction | Lesson `test_spoken_coefficient_and_complete_fraction` |
| 12 | Written `9x/12` | Lesson `test_score_answer_in_context` |
| 13 | Guided exercise 0, three quarters in eighths | Lesson `test_independent_question_differs_from_confirmed_worksheet`, ID 0 |
| 14 | Guided exercise 1, two thirds in sixths | Same test, ID 1 |
| 15 | Guided exercise 2, two fifths in tenths | Same test, ID 2 |
| 16 | Guided exercise 3, five sixths in eighteenths | Same test, ID 3 |
| 17 | Guided exercise 4, three fifths in twentieths | Same test, ID 4 |
| 18 | Guided exercise 5, red and blue parts | Same test, ID 5 |
| 19 | Guided exercise 6, notebook cost | Same test, ID 6 |
| 20 | Guided exercise 7, map distance | Same test, ID 7 |
| 21 | Guided exercise 8, `x + 7 = 11` | Same test, ID 8 |
| 22 | Guided exercise 9, `3x = 21` | Same test, ID 9 |
| 23 | Guided exercise 10, `x - 5 = 3` | Same test, ID 10 |
| 24 | Guided exercise 11, `3x + 2 = 17` | Same test, ID 11 |
| 25 | Guided exercise 12, `2x - 5 = 9` | Same test, ID 12 |
| 26 | Guided exercise 13, `3x/4 = ?x/12` | Same test, ID 13 |
| 27 | Guided exercise 14, `5x/6 = ?x/24` | Same test, ID 14 |
| 28 | A tutor question requesting the learner’s name never reaches the learner or conversation history | Safety `test_unsafe_tutor_output_is_blocked` checks the spoken prompt. API `test_rejects_entire_private_reply_without_history_or_content_logs` exercises the delivery and history boundaries. |
| 29 | Switching from fractions to the built-in equation clears previous conversation context | API `test_new_builtin_problem_drops_previous_followups` |
| 30 | A form from a discarded database branch cannot overwrite preferences at the same revision | Audit `test_old_preference_wire_retries_and_rejects_a_sibling_restore_branch` |
| 31 | A lost preference acknowledgement on the original wire format can be retried without another revision | Same test, initial write and retry without a mutation ID |
| 32 | Two older phones submit different reports with the same timestamp before any deletion | Audit `test_older_phones_see_a_same_clock_collision_before_any_deletion` |

The subsequent deleted-report and batched-restore regressions have separate coverage. See [the record sync contract](RECORD_SYNC.md). Other follow-up work and release evidence are tracked in [the master plan](MASTER_PLAN.md).
