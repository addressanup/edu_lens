package ai.edulens.glasses

import android.content.Context
import android.content.SharedPreferences
import android.util.Base64
import java.security.MessageDigest

// A restore can replace a timestamp-based ID while an alert is open. This ephemeral
// version stays in the current screen and is never written to storage or exported.
internal fun LessonReport.displayVersion(session: String): String {
  val bytes = (session + json().toString()).toByteArray(Charsets.UTF_8)
  return Base64.encodeToString(MessageDigest.getInstance("SHA-256").digest(bytes), Base64.NO_WRAP)
}

internal suspend fun <T> LearningRecord.withDisplayedReport(
  context: Context, session: String, id: String, version: String,
  action: (SharedPreferences?, LessonReport) -> T
): T = withReport(context, session, id) { record, report ->
  check(report.displayVersion(session) == version) { "The report changed. Review it before continuing." }
  action(record, report)
}
