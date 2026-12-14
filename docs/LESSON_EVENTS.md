# Lesson score events

## Phone-stand startup

The phone stand sends `source: "phone_stand"`, `reportTutorMode: true` and `reportEarlierPractice: true` on its `start` packet. With the tutor-mode flag, the server returns `tutorMode: "built_in_only"` or `"live_configured"` from its configuration. When both flags are boolean true, a `math` or `fractions` lesson also returns `earlierPractice: true` if the supplied history has a pending review or delayed check. Otherwise the field is absent. The invitation itself does not start a turn or call the provider.

On the first camera frame, the phone offers “use the example” for built-in practice or a page question for live tutoring. With `earlierPractice: true` it also offers “check what I remember”. A client requesting only tutor mode receives only the mode addition. Glasses and clients omitting the tutor-mode flag receive the original `{"type":"ready"}`. The phone accepts that reply from an older server and displays its original prompt.

## Practice scores

During built-in practice, the client sends an `ask` with a positive integer ID that increases within the connection. The Python lesson scores the answer locally. It attaches the result to the first `say` and repeats it on `done`. The first copy lets Android save a result even if the student interrupts speech or closes the connection before completion. The copy on `done` lets clients that read scores at completion see the same result.

| Event | What the client records |
| --- | --- |
| The client asks for a new independent item | A score with `result: "asked"` opens an attempt. |
| An answer is scored for that item | `matched` or `revisit` updates the open attempt. |
| The student explains the answer | The next scored turn updates that attempt with the method result. |
| The first `say` and `done` carry the same score | Android accepts one score for that issued turn. Replayed packets cannot create additional attempts. |
| A new problem is offered | Its `asked` score opens another attempt. |
| A packet names a future, unissued or noninteger ID | The attempt history and practice topic stay as they were. |
| A packet carries a fractional or string exercise ID | Ignore the invalid score. An exercise ID must be an integer. |
| A notice or completion without a score ends a turn | Ignore any later score for that turn. An assessment or support pause also closes scoring for subsequent turns. |
| The client cancels playback or asks another question | A late score for an earlier issued turn can still arrive. Once a newer score has been accepted, an older packet cannot replace it. |
| The connection closes after receipt of the first scored packet | Android keeps the result even when the screen or speaker never consumes the packet and `done` never reaches the client. |
| An older peer sends a score only on `done` | Android records it. A legacy `responded` flag records a response. Method validity requires an explicit `reasoningStatus`. |

When an answer and an interruption are already waiting on the server, the server sends the first scored `say` before it reads the next `cancel`, `ask` or `end`. The next control can still interrupt the remaining speech, visual and `done` packets. A broken connection can still prevent the first packet from reaching the client.

Score receipt is independent of the `heard` playback acknowledgement. Closing a lesson finalizes receipt for that connection. The next connection starts a new set of issued turns.

A built-in explanation, a guided review or a successfully delivered live math hint carries `guided: true` on `done`. A hint can be a brief question and can omit the practice topic. The phone records guided work after displaying the completed reply. Glasses record it after the reply finishes playing. Independent scores, worksheet readbacks and rejected hints do not set the marker. Older reports display only the guided evidence they contain.

## Display and speech

The [shared delivery rules](../mobile/modules/edulens-glasses/android/src/main/java/ai/edulens/glasses/ReplyDelivery.kt) apply to the current issued question. A complete, nonempty phone reply counts once on display. The phone acknowledges it immediately so a learner without audio can ask a follow-up. The heard total increases only if the speech engine completes that reply. Glasses acknowledge and count a reply after all its phrases have played. A repeat, interruption or late playback callback cannot add a second reply.

Completion closes the turn to later phrases, cues and notices. A notice ends an unfinished reply without recording completed delivery. During a pause the client drops stale narration and stops capture. A learner can still end the lesson. See the [phone](../mobile/modules/edulens-glasses/android/src/androidTest/java/ai/edulens/glasses/PhoneSpeechTest.kt) and [glasses](../mobile/modules/edulens-glasses/android/src/androidTestDual/java/ai/edulens/glasses/WearableLessonTest.kt) checks.

An image accepted before completion may still be rendering when speech ends. The glasses can [try the same final page once more](VERIFICATION.md#confirming-the-glasses-display) after a slow display failure. They record at most one cue and require a positive display acknowledgement on the original active turn. This never repeats speech, sends another question or changes a score.

## Follow-up questions

Both Android modes request `scoreVersion: 2` on the start packet. When a check follows guided review or a delayed check is due, the tutor includes `comparison` on the offer, answer, clarification and final method score. The value `similar` means the question uses the same form. The value `different` means the setting or form changed. A question offered without a previous comparison has neither label. The phone preserves this description in the report and export even when the earlier report is later removed.

An absent or unsupported score version uses the original packets. An older tutor ignores the request. A missing comparison stays unknown, even with an elapsed day count. A single saved check can supply the family view and the next lesson's history when the old report has an empty or missing attempts list. Sync preserves the original body, including on a family correction. The next lesson receives the item, answer, available method judgment and gap, and timestamp. [Format 4 record service](RECORD_SYNC.md)

Use the updated paired server before saving new comparisons. An older server can reject the optional report field on upload. If a phone has a pending save, retain its data and reconnect to the compatible server. The SQLite layout, existing records and item IDs are unchanged.

## Running the contract

Fixture version 1 contains eight synthetic traces. The fixture version identifies the test data. The delayed check uses a fixed seven-day interval. Android receives the comparison and final method score before a disconnect. The older completion-only trace checks that scores still work without a comparison. Additional traces cover unscored completion, a notice and a pause followed by late scores. The WebSocket handshake stays compatible with clients that send only `type` and `lesson`.

The Python tests send each trace’s questions and control messages through the real FastAPI WebSocket route and check each emitted JSON packet. For an interrupted trace, a held packet has already left the server. The Android test delivers the same packet later over a loopback WebSocket to the production connection listener. The legacy and malformed packets are explicit receiver-side inputs. Checkpoints compare the recorded attempts and topic, including the case where the UI queue is never read after a disconnect. Both suites use the same [JSON traces](../tests/fixtures/lesson_events/score_events_v1.json).

Run the Python cases with `python -m pytest tests/api/test_lesson_event_contract.py`. On the disposable Android test emulator, run the instrumentation class `ai.edulens.glasses.LessonScoreContractTest`. The fixtures are packaged only in the instrumentation APK. Neither suite needs a tutor provider, camera feed or microphone.
