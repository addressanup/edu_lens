package ai.edulens.glasses

import android.content.Context
import android.content.SharedPreferences
import org.json.JSONException
import org.json.JSONArray
import org.json.JSONObject

internal fun practiceCatalog(context: Context) =
  context.assets.open("school_practice.json").bufferedReader().use { JSONObject(it.readText()) }

internal fun fractionChecks(context: Context) =
  context.assets.open("fraction_checks.json").bufferedReader().use { JSONArray(it.readText()) }

internal data class FractionCheck(val item: Int, val result: String, val responded: Boolean? = null,
  val reasoningStatus: String? = null, val gap: String? = null, val elapsedDays: Int? = null) {
  fun json() = JSONObject().put("item", item).put("result", result).put("responded", responded)
    .put("reasoningStatus", reasoningStatus).put("gap", gap).put("elapsedDays", elapsedDays)

  companion object {
    fun read(data: JSONObject?): FractionCheck? {
      if (data == null) return null
      val item = data.optInt("item", -1)
      val result = data.optString("result")
      return if (item >= 0 && result in setOf("asked", "matched", "revisit"))
        FractionCheck(item, result, data.opt("responded") as? Boolean,
          data.optString("reasoningStatus").takeIf { it in setOf("valid", "misconception", "guessed_or_unclear") },
          data.optString("gap").takeIf { it in setOf("additive_scaling", "scale_factor", "inverse_operation") },
          data.optInt("elapsedDays", -1).takeIf { it >= 0 }) else null
    }
  }
}

internal data class LessonReport(val started: Long, val seconds: Long, val questions: Int, val answers: Int, val cues: Int,
  val practice: String?, val guided: Boolean = false, val check: FractionCheck? = null,
  val attempts: List<FractionCheck> = listOfNotNull(check), val source: String = "glasses") {
  fun json(): JSONObject = JSONObject().put("started", started).put("seconds", seconds).put("questions", questions)
    .put("answers", answers).put("cues", cues).put("practice", practice).put("guided", guided).put("check", check?.json())
    .put("source", source).put("attempts", JSONArray(attempts.map { it.json() }))

  fun save(prefs: SharedPreferences) = synchronized(Companion) {
    prefs.edit().putString("report", json().toString()).apply()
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
          data.optBoolean("guided"), check, attempts, data.optString("source", "glasses"))
      } catch (_: JSONException) { null }
    }

    fun read(prefs: SharedPreferences) = prefs.getString("report", null)?.let(::parse)

    @Synchronized fun delete(prefs: SharedPreferences, started: Long): Boolean {
      if (read(prefs)?.started != started) return false
      prefs.edit().remove("report").apply()
      return true
    }
  }
}

internal fun priorAttempts(context: Context, record: SharedPreferences?): JSONArray {
  val reports = if (record == null) sequenceOf(LessonReport.read(settings(context))).filterNotNull()
    else LearningRecord.index(record).dates.asSequence().filterNot { LearningRecord.flagged(record, it) }
      .mapNotNull { LearningRecord.report(record, it) }
  val history = JSONArray()
  for (report in reports) for (attempt in report.attempts.asReversed()) {
    if (attempt.result == "asked") continue
    history.put(JSONObject().put("item", attempt.item).put("result", attempt.result)
      .put("reasoningStatus", attempt.reasoningStatus).put("gap", attempt.gap).put("started", report.started))
    if (history.length() == 24) return history
  }
  return history
}
