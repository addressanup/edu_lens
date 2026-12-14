package ai.edulens.glasses

import android.content.Context
import android.content.SharedPreferences
import androidx.core.content.edit
import java.util.UUID
import java.util.WeakHashMap
import org.json.JSONException
import org.json.JSONArray
import org.json.JSONObject

internal fun practiceCatalog(context: Context) =
  context.assets.open("school_practice.json").bufferedReader().use { JSONObject(it.readText()) }

internal fun fractionChecks(context: Context) =
  context.assets.open("fraction_checks.json").bufferedReader().use { input ->
    val items = JSONArray(input.readText())
    (0 until items.length()).map { items.getJSONObject(it) }.associateBy { it.getInt("id") }
  }

internal data class FractionCheck(val item: Int, val result: String, val responded: Boolean? = null,
  val reasoningStatus: String? = null, val gap: String? = null, val elapsedDays: Int? = null,
  val comparison: String? = null) {
  fun json() = JSONObject().put("item", item).put("result", result).put("responded", responded)
    .put("reasoningStatus", reasoningStatus).put("gap", gap).put("elapsedDays", elapsedDays).put("comparison", comparison)

  companion object {
    fun read(data: JSONObject?): FractionCheck? {
      if (data == null) return null
      val item = data.optInt("item", -1)
      val result = data.optString("result")
      return if (item >= 0 && result in setOf("asked", "matched", "revisit"))
        FractionCheck(item, result, data.opt("responded") as? Boolean,
          data.optString("reasoningStatus").takeIf { it in setOf("valid", "misconception", "guessed_or_unclear") },
          data.optString("gap").takeIf { it in setOf("additive_scaling", "scale_factor", "inverse_operation") },
          data.optInt("elapsedDays", -1).takeIf { it >= 0 },
          data.optString("comparison").takeIf { it == "similar" || it == "different" }) else null
    }
  }
}

internal data class LessonReport(val started: Long, val seconds: Long, val questions: Int, val answers: Int, val cues: Int,
  val practice: String?, val guided: Boolean = false, val check: FractionCheck? = null,
  val attempts: List<FractionCheck> = listOfNotNull(check), val source: String = "glasses",
  val lessonId: String = UUID.randomUUID().toString(), val displayed: Int? = null, val heard: Int? = null) {
  fun json(): JSONObject = JSONObject().put("started", started).put("seconds", seconds).put("questions", questions)
    .put("answers", answers).put("cues", cues).put("practice", practice).put("guided", guided).put("check", check?.json())
    .put("source", source).put("lessonId", lessonId).put("displayed", displayed).put("heard", heard)
    .put("attempts", JSONArray(attempts.map { it.json() }))

  fun save(prefs: SharedPreferences) = synchronized(Companion) {
    prefs.edit { putString("report", json().toString()) }
  }

  companion object {
    fun parse(saved: String): LessonReport? {
      return try {
        val data = JSONObject(saved)
        val check = FractionCheck.read(data.optJSONObject("check"))
        val attempts = data.optJSONArray("attempts")?.let { array ->
          (0 until array.length()).mapNotNull { FractionCheck.read(array.optJSONObject(it)) }
        } ?: listOfNotNull(check)
        LessonReport(data.getLong("started"), data.getLong("seconds"), data.getInt("questions"),
          data.getInt("answers"), data.getInt("cues"), data.optString("practice").takeUnless { it.isEmpty() || it == "null" },
          data.optBoolean("guided"), check, attempts, data.optString("source", "glasses"),
          data.optString("lessonId", "legacy-${data.getLong("started")}"),
          data.optInt("displayed", -1).takeIf { it >= 0 }, data.optInt("heard", -1).takeIf { it >= 0 })
      } catch (_: JSONException) { null }
    }

    fun read(prefs: SharedPreferences) = prefs.getString("report", null)?.let(::parse)

    @Synchronized fun delete(prefs: SharedPreferences, lessonId: String): Boolean {
      if (read(prefs)?.lessonId != lessonId) return false
      prefs.edit { remove("report") }
      return true
    }
  }
}

// SharedPreferences retains the current body. A replacement gets a new lookup and a deleted
// body can be collected. Never cache eligibility, order or the learner's selection.
private data class PracticeEvidence(val started: Long, val attempts: List<FractionCheck>)
private val attemptCache = WeakHashMap<String, PracticeEvidence>()

private fun attemptsFor(body: String): PracticeEvidence? = synchronized(attemptCache) {
  attemptCache.getOrPut(body) {
    val report = LessonReport.parse(body) ?: return null
    // A restored summary may be the only evidence. Leave the saved report and its sync identity intact.
    PracticeEvidence(report.started, report.attempts.ifEmpty { listOfNotNull(report.check) })
  }
}

internal fun priorAttempts(context: Context, record: SharedPreferences?): JSONArray {
  val bodies = if (record == null) listOfNotNull(settings(context).getString("report", null))
    else LearningRecord.practiceHistory(record)
  val history = JSONArray()
  // Keep the last exposure per item and the last answer per skill, even if a later offer
  // went unanswered. The current catalog fits in 15 + 5 of the 24 handshake slots.
  val catalog = fractionChecks(context).filterValues { !it.optBoolean("retired") }
  val unseen = catalog.keys.toMutableSet()
  val unanswered = catalog.values.mapTo(mutableSetOf()) { it.getString("skill") }
  for (report in bodies.asSequence().mapNotNull(::attemptsFor)) for (attempt in report.attempts.asReversed()) {
    val item = catalog[attempt.item] ?: continue
    val latestAnswer = attempt.result != "asked" && unanswered.remove(item.getString("skill"))
    if (!unseen.remove(attempt.item) && !latestAnswer) continue
    history.put(JSONObject().put("item", attempt.item).put("result", attempt.result)
      .put("reasoningStatus", attempt.reasoningStatus).put("gap", attempt.gap).put("started", report.started))
    if ((unseen.isEmpty() && unanswered.isEmpty()) || history.length() == 24) return history
  }
  return history
}
