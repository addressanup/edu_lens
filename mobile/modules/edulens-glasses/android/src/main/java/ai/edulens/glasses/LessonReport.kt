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

internal data class FractionCheck(val item: Int, val result: String, val responded: Boolean) {
  fun json() = JSONObject().put("item", item).put("result", result).put("responded", responded)

  companion object {
    fun read(data: JSONObject?): FractionCheck? {
      if (data == null) return null
      val item = data.optInt("item", -1)
      val result = data.optString("result")
      return if (item >= 0 && result in setOf("asked", "matched", "revisit"))
        FractionCheck(item, result, data.optBoolean("responded")) else null
    }
  }
}

internal data class LessonReport(val started: Long, val seconds: Long, val questions: Int, val answers: Int, val cues: Int,
  val practice: String?, val guided: Boolean = false, val check: FractionCheck? = null,
  val attempts: List<FractionCheck> = listOfNotNull(check)) {
  fun json(): JSONObject = JSONObject().put("started", started).put("seconds", seconds).put("questions", questions)
    .put("answers", answers).put("cues", cues).put("practice", practice).put("guided", guided).put("check", check?.json())
    .put("attempts", JSONArray(attempts.map { it.json() }))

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
          data.optBoolean("guided"), check, attempts)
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
