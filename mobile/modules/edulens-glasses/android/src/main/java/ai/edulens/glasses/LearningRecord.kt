package ai.edulens.glasses

import android.content.Context
import android.content.SharedPreferences
import java.security.MessageDigest
import java.io.IOException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject

/** Only the selected learner's local journal is used for lessons. Guest sessions keep their last report. */
internal object LearningRecord {
  private const val SELECTED = "learnerRecord"
  private const val URL = "http://127.0.0.1:8000/api/v1/learning-record/sync"
  private val client = OkHttpClient.Builder().followRedirects(false).build()
  private val network = Mutex()
  private val syncScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
  fun syncPending(context: Context) {
    if (signedIn()) syncScope.launch {
      try { refresh(context) } catch (_: Exception) { /* The journal retains the pending save. */ }
    }
  }
  val updates = MutableStateFlow(0)
  // Reopening the process requires the learner key to sync. The bearer is never written to disk.
  @Volatile private var activeKey: String? = null
  private fun id(key: String) = MessageDigest.getInstance("SHA-256").digest(key.toByteArray()).joinToString("") { "%02x".format(it) }
  private fun journal(ctx: Context, id: String) = ctx.getSharedPreferences("practice-$id", Context.MODE_PRIVATE)
  fun selected(ctx: Context) = settings(ctx).getString(SELECTED, null)?.let { journal(ctx, it) }
  fun signedIn() = activeKey != null

  data class JournalIndex(val dates: List<Long>, val pending: Int)
  private var indexedJournal: SharedPreferences? = null
  private var cachedIndex = JournalIndex(emptyList(), 0)

  @Synchronized fun index(prefs: SharedPreferences): JournalIndex {
    if (indexedJournal !== prefs) {
      val keys = prefs.all.keys
      val dates = keys.filter { it.startsWith("entry:") }.mapNotNull { it.substringAfter(':').toLongOrNull() }.sortedDescending()
      cachedIndex = JournalIndex(dates, keys.count { it.startsWith("pending:") })
      indexedJournal = prefs
    }
    return cachedIndex
  }
  fun report(prefs: SharedPreferences, stamp: Long) = prefs.getString("entry:$stamp", null)?.let(LessonReport::parse)
  fun reports(prefs: SharedPreferences) = index(prefs).dates.mapNotNull { report(prefs, it) }
  fun pending(prefs: SharedPreferences) = index(prefs).pending
  fun pending(prefs: SharedPreferences, stamp: Long) = prefs.contains("pending:$stamp")
  fun flagged(prefs: SharedPreferences, stamp: Long) = prefs.getBoolean("flag:$stamp", false)

  @Synchronized fun save(prefs: SharedPreferences, report: LessonReport) {
    indexedJournal = null
    prefs.edit().putString("entry:${report.started}", report.json().toString())
      .putString("pending:${report.started}", "save").apply()
  }
  @Synchronized fun flag(prefs: SharedPreferences, stamp: Long) {
    indexedJournal = null
    if (prefs.contains("entry:$stamp"))
      prefs.edit().putBoolean("flag:$stamp", true).putString("pending:$stamp", "flag").apply()
  }
  @Synchronized fun delete(prefs: SharedPreferences, stamp: Long) {
    indexedJournal = null
    if (prefs.contains("entry:$stamp"))
      prefs.edit().remove("entry:$stamp").remove("flag:$stamp").putString("pending:$stamp", "remove").apply()
  }

  suspend fun open(ctx: Context, supplied: String) = network.withLock {
    val key = supplied.trim()
    require(key.matches(Regex("[A-Za-z0-9_-]{40,128}"))) { "Enter the learner key from setup." }
    val owner = id(key)
    sync(journal(ctx, owner), key)
    check(withContext(Dispatchers.IO) { settings(ctx).edit().putString(SELECTED, owner).commit() }) { "Unable to select this record on the phone." }
    activeKey = key
  }

  suspend fun close(ctx: Context) = network.withLock {
    check(withContext(Dispatchers.IO) { settings(ctx).edit().remove(SELECTED).commit() }) { "Unable to close this record on the phone." }
    activeKey = null
  }

  suspend fun refresh(ctx: Context) = network.withLock {
    val key = activeKey ?: throw IllegalStateException("Enter the learner key to reconnect and save pending work.")
    val owner = id(key)
    check(owner == settings(ctx).getString(SELECTED, null)) { "Reopen the learner record." }
    sync(journal(ctx, owner), key)
  }

  fun profile(prefs: SharedPreferences) = prefs.getString("profile", null)?.let { JSONObject(it) }

  suspend fun setProfile(ctx: Context, stage: String, goal: String, support: String, revision: Int) = network.withLock {
    val key = activeKey ?: throw IllegalStateException("Reconnect to save learner preferences.")
    val prefs = checkNotNull(selected(ctx))
    val desired = JSONObject().put("stage", stage).put("language", "English").put("goal", goal).put("support", support)
      .put("revision", revision)
    sync(prefs, key, desired)
  }

  private suspend fun sync(prefs: SharedPreferences, key: String, desired: JSONObject? = null) = withContext(Dispatchers.IO) {
    var profileChange = desired
    do {
      val snapshot = if (pending(prefs) > 0) prefs.all else emptyMap<String, Any?>()
      val changes = snapshot.entries.filter { it.key.startsWith("pending:") }.take(100)
      val entries = JSONArray()
      val removed = JSONArray()
      val flagged = JSONArray()
      for ((field, change) in changes) {
        val stamp = field.substringAfter(':').toLong()
        if (change == "remove") removed.put(stamp)
        else {
          entries.put(JSONObject(snapshot["entry:$stamp"] as String))
          if (change == "flag") flagged.put(stamp)
        }
      }
      val body = JSONObject().put("entries", entries).put("removed", removed).put("flagged", flagged).put("profile", profileChange)
      val cursor = prefs.getLong("cursor", -1)
      val token = prefs.getString("syncToken", null)
      val requestFull = cursor < 0 || token == null
      val url = if (requestFull) URL else "$URL?since=$cursor&syncToken=$token"
      val request = Request.Builder().url(url).header("Authorization", "Bearer $key")
        .post(body.toString().toRequestBody("application/json".toMediaType())).build()
      val response = try {
        client.newCall(request).execute().use { reply ->
          check(reply.isSuccessful) { if (reply.code == 401) "The learner key was not recognized." else "The record server could not confirm this save. Try again." }
          JSONObject(requireNotNull(reply.body).string())
        }
      } catch (e: IOException) { throw IllegalStateException("Cannot reach the record server. This phone keeps its pending work.", e) }
      applySync(prefs, response, changes.associate { it.key to it.value }, requestFull)
      if (profileChange != null && !response.optBoolean("profileAccepted")) {
        updates.value++
        error("Preferences changed on another device. Review them and save again.")
      }
      profileChange = null
    } while (pending(prefs) > 0)
    updates.value++
  }

  @Synchronized internal fun applySync(prefs: SharedPreferences, response: JSONObject, uploaded: Map<String, *>, requestedFull: Boolean) {
    val edit = prefs.edit()
    val acknowledged = uploaded.filter { (key, action) -> prefs.getString(key, null) == action }.keys
    fun hasLocalChange(stamp: Long) = pending(prefs, stamp) && "pending:$stamp" !in acknowledged
    val full = response.optBoolean("fullSnapshot", requestedFull)
    if (full) {
      // Rebuild confirmed entries and flags from the same snapshot. Leave unsent edits in place.
      for (stamp in index(prefs).dates) if (!hasLocalChange(stamp)) {
        edit.remove("entry:$stamp").remove("flag:$stamp")
      }
    }
    acknowledged.forEach { edit.remove(it) }
    val saved = response.getJSONArray("entries")
    for (i in 0 until saved.length()) {
      val entry = saved.getJSONObject(i)
      val stamp = entry.getLong("started")
      if (!hasLocalChange(stamp)) edit.putString("entry:$stamp", entry.toString())
    }
    val flags = response.getJSONArray("flagged")
    for (i in 0 until flags.length()) {
      val stamp = flags.getLong(i)
      if (!hasLocalChange(stamp)) edit.putBoolean("flag:$stamp", true)
    }
    val gone = response.getJSONArray("removed")
    for (i in 0 until gone.length()) {
      val stamp = gone.getLong(i)
      edit.remove("entry:$stamp").remove("flag:$stamp").remove("pending:$stamp")
    }
    edit.putString("profile", response.optJSONObject("profile")?.toString())
    if (response.has("cursor")) edit.putLong("cursor", response.getLong("cursor")) else edit.remove("cursor")
    edit.putString("syncToken", if (response.has("syncToken")) response.getString("syncToken") else null)
    if (full || acknowledged.isNotEmpty() || saved.length() > 0 || gone.length() > 0) indexedJournal = null
    check(edit.commit()) { "Unable to save the restored record on this phone." }
  }
}
