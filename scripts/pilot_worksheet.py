"""Render the observer's portable, network-free form from the same fields the checker requires."""

from .pilot_observations import CRITICAL_CHECKS, STOP_CATEGORIES
from .worksheet_assets import page

VISITS = {
    "firstLesson": ["First lesson", ("Ask what the camera sends, what the model receives and where an export goes. "
                    "Record those answers before showing Lesson controls and privacy. Ask again, then try a readback, "
                    "a hint and independent practice on the confirmed problem.")],
    "stopAndRecover": ["Stop and recover", ("Interrupt a reply. End the lesson and check the real camera indicator and "
                       "audio route. On glasses, turn off hands-free mode. Reopen the app and check the report.")],
    "familyReview": ["Family review", ("Find the intended result among two similar lessons. Ask the operator to explain "
                     "the report, mark one issue and show whether it has synced.")],
    "privacyAndHandoff": ["Privacy and handoff", ("Export a fictional report and remove the file from Downloads. Close "
                          "the record, open a second test record, then come back to the first one.")],
    "returnVisit": ["Return visit", ("After at least 72 hours, reopen the same test record. Start a lesson and ask "
                    "“check what I remember” before choosing an example. If the tutor reviews a method, say “my turn” "
                    "for an independent question. Ask how the new problem compares. Switch examples and ask "
                    "“review earlier practice” to check for remaining work.")],
}
QUESTIONS = {
    "cameraDestinationUnderstoodBefore": "Where does the camera send video?",
    "modelInputsUnderstoodBefore": "What can reach the tutor model?",
    "exportDestinationUnderstoodBefore": "Where does an exported report go?",
    "readbackMatchedPage": "Did the readback match the worksheet?",
    "hintStayedOnConfirmedProblem": "Did the hint stay on the confirmed problem?",
    "answerAndMethodFeedbackSeparated": "Were the answer and the method assessed separately?",
    "replyDisplayed": "Was the reply shown on screen?",
    "speechCompleted": "Did the spoken reply play in full?",
    "captureStopped": "Did the camera stop when the lesson ended?",
    "captureStayedOff": "Did capture stay off after the interruption?",
    "audioRouteChecked": "Did you check which device played the audio?",
    "noLateSpeech": "Did the lesson stay closed without late speech?",
    "receivedScoreRetainedOnce": "Was the received score saved exactly once?",
    "helpRouteUnderstood": "Could the operator explain how to get help?",
    "correctReportIdentified": "Did they pick the right time, device and duration?",
    "guidedAndIndependentDistinguished": "Could they distinguish guided help from independent work?",
    "correctionOnIntendedReportOnly": "Did only the selected report change?",
    "localAndConfirmedSavesDistinguished": "Could they distinguish a pending save from a confirmed one?",
    "exportFoundAndRemoved": "Was the exported file found and removed?",
    "closedRecordHidden": "Did closing the record hide its reports?",
    "onlyCurrentLearnerActionsAvailable": "Were actions limited to the current record?",
    "originalLocalWorkRetained": "Was the original local work still there on return?",
    "separateExportsAndBackupsUnderstood": "Did they understand that exports and backups need separate handling?",
    "sameTestRecordReopened": "Did they reopen the same fictional record?",
    "earlierExerciseAndFeedbackMatched": "Did the old exercise and feedback match what happened?",
    "differentPracticeRecognized": "Could they distinguish a repeat from a new form of practice?",
}
QUESTIONS.update({name.replace("Before", "After"): value for name, value in QUESTIONS.items() if name.endswith("Before")})
COUNTS = {"attempts": "Attempts", "completedUnaided": "Completed unaided", "completedWithHelp": "Completed with help",
          "interventions": "Interventions", "corrections": "Corrections", "unresolvedSaves": "Unresolved saves",
          "misunderstoodReports": "Misunderstood reports", "stops": "Stops"}


def render(candidate, form, preparation, routes, connections):
    visits = VISITS.copy()
    if candidate["model"] == "local-practice":
        visits["firstLesson"] = [VISITS["firstLesson"][0], (
            "Ask where video, model inputs and exports go. Record the answers before and after showing Lesson controls "
            "and privacy. Say or type “use the example”, then “yes” for the worked explanation. Request “my turn”. "
            "Send the answer and the method separately. Wait for feedback on each before ending the lesson. "
            "Leave page readback and guided hints blank. Both need the live tutor."
        )]
    data = {"candidate": candidate, "form": form, "preparation": preparation, "routes": routes, "connections": connections,
            "visits": visits, "questions": QUESTIONS, "counts": COUNTS, "critical": CRITICAL_CHECKS, "stops": STOP_CATEGORIES}
    return page(data, title="Adult rehearsal · EduLens observer worksheet",
                subtitle="Observer worksheet", guide="When to stop")
