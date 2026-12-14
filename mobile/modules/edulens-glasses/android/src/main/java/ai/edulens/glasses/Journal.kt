package ai.edulens.glasses

import android.content.SharedPreferences
import java.nio.ByteBuffer
import java.util.UUID
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec
import org.json.JSONObject

/** A journal is local to one learner. Lesson identity survives a clock reset or device change. */
internal data class HistoryItem(val id: String, val started: Long)

/** Optional elapsed work counters for the native experiment. Scoped to one sync, with no learner data. */
internal class JournalTiming {
  var indexNanos = 0L
  var indexRebuilds = 0
  var responseApplyNanos = 0L
  var commitNanos = 0L
}

internal inline fun <T> JournalTiming?.timed(record: JournalTiming.(Long) -> Unit, work: () -> T): T {
  if (this == null) return work()
  val start = System.nanoTime()
  try { return work() } finally { record(System.nanoTime() - start) }
}

internal fun SharedPreferences.Editor.storeEntry(id: String, entry: JSONObject): SharedPreferences.Editor =
  putString("entry:$id", entry.toString()).putLong("started:$id", entry.getLong("started")).remove("deleteToken:$id")

internal fun SharedPreferences.Editor.removeEntry(id: String): SharedPreferences.Editor =
  remove("entry:$id").remove("started:$id").remove("flag:$id").remove("deleteToken:$id")

internal data class PendingWrite(val action: String, val operation: String?, val raw: String?, val deleteToken: String? = null) {
  fun matches(prefs: SharedPreferences, id: String) = prefs.getString("pending:$id", null) == action &&
    prefs.getString("operation:$id", null) == operation && prefs.getString("entry:$id", null) == raw &&
    prefs.getString("pendingDeleteToken:$id", null) == deleteToken
}

internal fun SharedPreferences.Editor.queueWrite(id: String, action: String): SharedPreferences.Editor =
  putString("pending:$id", action).putString("operation:$id", UUID.randomUUID().toString()).remove("pendingDeleteToken:$id")

internal fun SharedPreferences.Editor.clearWrite(id: String): SharedPreferences.Editor =
  remove("pending:$id").remove("operation:$id").remove("pendingDeleteToken:$id")

/** Private to this learner and stable across retries and their phones. No server evidence is retained. */
private fun reviewId(owner: String, report: LessonReport): String {
  val mac = Mac.getInstance("HmacSHA256")
  mac.init(SecretKeySpec(owner.toByteArray(Charsets.UTF_8), "HmacSHA256"))
  val bytes = mac.doFinal(("edulens/local-review/v1\u0000" + report.json().toString()).toByteArray(Charsets.UTF_8))
  bytes[6] = ((bytes[6].toInt() and 15) or 0x80).toByte()
  bytes[8] = ((bytes[8].toInt() and 63) or 0x80).toByte()
  val buffer = ByteBuffer.wrap(bytes)
  return UUID(buffer.long, buffer.long).toString()
}

internal fun SharedPreferences.Editor.holdForReview(prefs: SharedPreferences, owner: String, id: String) {
  val raw = requireNotNull(prefs.getString("entry:$id", null))
  val report = requireNotNull(LessonReport.parse(raw))
  val review = reviewId(owner, report)
  putString("review:$review", raw)
  if (prefs.getBoolean("flag:$id", false)) putBoolean("reviewFlag:$review", true)
}

/** Keep a queued operation and its evidence in one checked disk commit before network I/O. */
internal inline fun SharedPreferences.commitJournal(message: String, timing: JournalTiming? = null,
                                                    change: (SharedPreferences.Editor) -> Unit) {
  val editor = edit()
  change(editor)
  check(timing.timed({ commitNanos += it }) { editor.commit() }) { message }
}

/** Rewrite v1 keys together, including deletions that no longer have a corresponding entry. */
internal fun migrateJournal(prefs: SharedPreferences) {
  if (prefs.getInt("format", 1) == 2) return
  val snapshot = prefs.all
  val stamps = snapshot.keys.mapNotNull { key ->
    if (key.substringBefore(':') in setOf("entry", "flag", "pending")) key.substringAfter(':').toLongOrNull()
    else null
  }.toSet()
  prefs.commitJournal("Unable to upgrade the learner record on this phone.") { edit ->
    for (stamp in stamps) {
      val raw = snapshot["entry:$stamp"] as? String
      val report = raw?.let(LessonReport::parse)
      val action = snapshot["pending:$stamp"] as? String
      if ((raw != null && report?.started != stamp) || (report == null && action in setOf("save", "flag"))) {
        // Leave the unreadable row and flag untouched for recovery. Exclude its operation
        // from uploads so the rest of this learner's journal can still sync.
        edit.putBoolean("needsRecovery", true)
        if (action != null) edit.putString("recovery:pending:$stamp", action).remove("pending:$stamp")
        continue
      }
      val entry = raw?.let { JSONObject(it) }
      val id = report?.lessonId ?: "legacy-$stamp"
      if (entry != null) edit.storeEntry(id, entry.put("lessonId", id))
      if (snapshot["flag:$stamp"] == true) edit.putBoolean("flag:$id", true)
      if (action != null) edit.putString("pending:$id", action)
      edit.removeEntry(stamp.toString()).remove("pending:$stamp")
    }
    // Force one full reconcile to obtain IDs and counters previously omitted on the wire.
    edit.remove("cursor").remove("syncToken").putInt("format", 2)
  }
}
