package ai.edulens.glasses

import android.content.Context
import android.content.SharedPreferences
import androidx.core.content.edit
import java.util.UUID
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
  private const val PROFILE_EDIT = "pendingProfile"
  private const val STALE_PROFILE = "Preferences changed on another device. Review them and save again."
  private const val SELECTED = "learnerRecord"
  private const val URL = "http://127.0.0.1:8000/api/v1/learning-record/sync?format=4"
  private const val UNCONFIRMED_REMOVALS = "unconfirmedRemovals"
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

  // This opaque handle expires even if the next learner has the same lesson IDs,
  // or the same record is closed and reopened while Android shows the file picker.
  private var session = UUID.randomUUID().toString()
  data class Selection(val session: String, val record: SharedPreferences?, val connected: Boolean)
  @Synchronized fun selection(ctx: Context) = Selection(session, selected(ctx), signedIn())

  @Synchronized private fun select(ctx: Context, owner: String?, key: String?) {
    val saved = settings(ctx).edit().putString(SELECTED, owner).commit()
    session = UUID.randomUUID().toString()
    activeKey = if (saved) key else null
    check(saved) { "Unable to change the selected record on this phone." }
  }

  @Synchronized private fun requireSession(expected: String) {
    check(expected == session) { "The learner changed. Open the report again." }
  }

  suspend fun <T> withReport(ctx: Context, expected: String, id: String,
                             action: (SharedPreferences?, LessonReport) -> T): T = network.withLock {
    requireSession(expected)
    withContext(Dispatchers.IO) {
      val prefs = selected(ctx)
      val lesson = if (prefs == null) LessonReport.read(settings(ctx)) else report(prefs, id)
      check(lesson != null && lesson.lessonId == id) { "This lesson is no longer available." }
      action(prefs, lesson)
    }
  }

  data class JournalIndex(val history: List<HistoryItem>, val pending: Int, val reviewIds: List<String> = emptyList())
  private val historyOrder = compareByDescending<HistoryItem> { it.started }.thenBy { it.id }
  private var indexedJournal: SharedPreferences? = null
  private var cachedIndex = JournalIndex(emptyList(), 0)
  private var pendingIds = mutableSetOf<String>()

  fun index(prefs: SharedPreferences): JournalIndex = index(prefs, null)

  @Synchronized private fun index(prefs: SharedPreferences, timing: JournalTiming?): JournalIndex {
    if (indexedJournal !== prefs) {
      timing?.let { it.indexRebuilds++ }
      timing.timed({ indexNanos += it }) {
        migrateJournal(prefs)
        val entries = prefs.all
        val history = entries.mapNotNull { (field, value) ->
          if (field.startsWith("started:") && value is Long) HistoryItem(field.substringAfter(':'), value) else null
        }.sortedWith(historyOrder)
        pendingIds = entries.keys.filter { it.startsWith("pending:") }.mapTo(mutableSetOf()) { it.substringAfter(':') }
        cachedIndex = JournalIndex(history, pendingIds.size,
          entries.keys.filter { it.startsWith("review:") }.map { it.substringAfter(':') }.sorted())
        indexedJournal = prefs
      }
    }
    return cachedIndex
  }

  /** Take a consistent batch while other callbacks on this phone may be saving or editing a report. */
  @Synchronized private fun pendingWrites(prefs: SharedPreferences, timing: JournalTiming?): Map<String, PendingWrite> {
    index(prefs, timing)
    return pendingIds.take(100).associateWith { id ->
      PendingWrite(requireNotNull(prefs.getString("pending:$id", null)), prefs.getString("operation:$id", null),
        prefs.getString("entry:$id", null), prefs.getString("pendingDeleteToken:$id", null))
    }
  }
  fun report(prefs: SharedPreferences, id: String) = prefs.getString("entry:$id", null)?.let(LessonReport::parse)
  /** Snapshot eligible bodies under the same lock as save, sync, flag and delete. Parse outside it. */
  @Synchronized fun practiceHistory(prefs: SharedPreferences): List<String> =
    index(prefs).history.mapNotNull { item ->
      if (flagged(prefs, item.id)) null else prefs.getString("entry:${item.id}", null)
    }
  fun reports(prefs: SharedPreferences) = index(prefs).history.mapNotNull { report(prefs, it.id) }
  fun pending(prefs: SharedPreferences) = index(prefs).pending
  fun pending(prefs: SharedPreferences, id: String) = prefs.contains("pending:$id")
  fun flagged(prefs: SharedPreferences, id: String) = prefs.getBoolean("flag:$id", false)
  @Synchronized fun unresolved(prefs: SharedPreferences) = index(prefs).reviewIds.mapNotNull { id ->
    prefs.getString("review:$id", null)?.let(LessonReport::parse)?.copy(lessonId = id)
  }.sortedByDescending { it.started }

  fun unresolvedFlagged(prefs: SharedPreferences, id: String) = prefs.getBoolean("reviewFlag:$id", false)

  suspend fun resolve(ctx: Context, expected: String, id: String, keepSeparate: Boolean) = network.withLock {
    requireSession(expected)
    val prefs = checkNotNull(selected(ctx)) { "Open the learner record." }
    withContext(Dispatchers.IO) { resolveLocal(prefs, id, keepSeparate) }
  }

  @Synchronized internal fun resolveLocal(prefs: SharedPreferences, id: String, keepSeparate: Boolean): Boolean {
    val raw = prefs.getString("review:$id", null) ?: return false
    prefs.commitJournal("Unable to store your review choice on this phone.") { edit ->
      edit.remove("review:$id").remove("reviewFlag:$id")
      if (keepSeparate && prefs.getString("pending:$id", null) != "remove") {
        val entry = requireNotNull(LessonReport.parse(raw)).copy(lessonId = id).json()
        val flag = unresolvedFlagged(prefs, id) || flagged(prefs, id)
        edit.storeEntry(id, entry).queueWrite(id, if (flag) "flag" else "save")
        if (flag) edit.putBoolean("flag:$id", true)
      }
      indexedJournal = null
    }
    updates.value++
    return true
  }

  @Synchronized fun save(prefs: SharedPreferences, report: LessonReport, timing: JournalTiming? = null) {
    val id = report.lessonId
    val previous = if (indexedJournal === prefs) prefs.getLong("started:$id", Long.MIN_VALUE) else null
    val pendingFlag = prefs.getString("pending:$id", null) == "flag"
    // A pending correction travels with the local report through retries and conflict resolution.
    // A confirmed correction belongs to the stored body and must not transfer to a different one.
    val clearConfirmedFlag = !pendingFlag && flagged(prefs, id) && this.report(prefs, id) != report
    prefs.edit {
      storeEntry(id, report.json()).queueWrite(id, if (pendingFlag) "flag" else "save")
      if (clearConfirmedFlag) remove("flag:$id")
    }
    if (previous != null) timing.timed({ indexNanos += it }) {
      var history = cachedIndex.history
      if (previous != report.started) {
        // Rebuild once on demand for a burst of offline saves or a changed timestamp.
        if (previous != Long.MIN_VALUE || pendingIds.isNotEmpty()) {
          indexedJournal = null
          return
        }
        // The bridge can still be reading an earlier snapshot.
        val item = HistoryItem(id, report.started)
        val position = history.binarySearch(item, historyOrder)
        if (position >= 0) {
          indexedJournal = null
          return
        }
        history = history.toMutableList().apply { add(-position - 1, item) }
      }
      pendingIds.add(id)
      cachedIndex = cachedIndex.copy(history = history, pending = pendingIds.size)
    }
  }
  @Synchronized fun flag(prefs: SharedPreferences, id: String) {
    indexedJournal = null
    if (prefs.contains("entry:$id"))
      prefs.edit { putBoolean("flag:$id", true).queueWrite(id, "flag") }
  }
  @Synchronized fun delete(prefs: SharedPreferences, id: String) {
    indexedJournal = null
    if (prefs.contains("entry:$id")) {
      val receipt = prefs.getString("deleteToken:$id", null)
      prefs.commitJournal("Unable to store the deletion on this phone.") { edit ->
        edit.removeEntry(id).queueWrite(id, "remove").putString("pendingDeleteToken:$id", receipt)
      }
    }
  }

  // Different offline reports from older phones can share a timestamp-based ID. Preserve
  // both copies. Commit the replacement ID before retrying so a lost response is harmless.
  @Synchronized private fun separateCollision(prefs: SharedPreferences, owner: String, id: String,
                                             sent: PendingWrite, replacement: String?) {
    val action = prefs.getString("pending:$id", null) ?: return
    if (action != "remove" && prefs.getString("entry:$id", null) != sent.raw) return
    prefs.commitJournal("Unable to keep conflicting reports on this phone.") { edit ->
      edit.removeEntry(id).clearWrite(id).remove("cursor").remove("syncToken")
      // If the user discarded the local copy while the upload was in flight, the other
      // device's report must survive. A full resync will restore it.
      if (action != "remove" && replacement == null) {
        edit.holdForReview(prefs, owner, id)
      } else if (action != "remove" && replacement != null && prefs.getString("pending:$replacement", null) != "remove") {
        val entry = JSONObject(requireNotNull(prefs.getString("entry:$id", null)))
        val flag = flagged(prefs, id) || flagged(prefs, replacement)
        edit.storeEntry(replacement, entry.put("lessonId", replacement)).queueWrite(replacement, if (flag) "flag" else "save")
        if (flag) edit.putBoolean("flag:$replacement", true)
      }
      indexedJournal = null
    }
  }

  suspend fun open(ctx: Context, supplied: String, timing: JournalTiming? = null) = network.withLock {
    val key = supplied.trim()
    require(key.matches(Regex("[A-Za-z0-9_-]{40,128}"))) { "Enter the learner key from setup." }
    val owner = id(key)
    sync(journal(ctx, owner), key, timing = timing)
    withContext(Dispatchers.IO) { select(ctx, owner, key) }
  }

  suspend fun close(ctx: Context) = network.withLock {
    withContext(Dispatchers.IO) { select(ctx, null, null) }
  }

  suspend fun refresh(ctx: Context, timing: JournalTiming? = null) = network.withLock {
    val key = activeKey ?: throw IllegalStateException("Enter the learner key to reconnect and save pending work.")
    val owner = id(key)
    check(owner == settings(ctx).getString(SELECTED, null)) { "Reopen the learner record." }
    sync(journal(ctx, owner), key, timing = timing)
  }

  fun profile(prefs: SharedPreferences) = prefs.getString("profile", null)?.let { JSONObject(it) }

  suspend fun setProfile(ctx: Context, stage: String, goal: String, support: String, revision: Int, versionToken: String? = null, expectedSession: String? = null) = network.withLock {
    expectedSession?.let(::requireSession)
    val key = activeKey ?: throw IllegalStateException("Reconnect to save learner preferences.")
    val prefs = checkNotNull(selected(ctx))
    val desired = JSONObject().put("stage", stage).put("language", "English").put("goal", goal).put("support", support)
      .put("revision", revision).put("versionToken", versionToken)
    sync(prefs, key, desired)
  }

  private suspend fun sync(prefs: SharedPreferences, key: String, desired: JSONObject? = null,
                           timing: JournalTiming? = null) = withContext(Dispatchers.IO) {
    // Persist the exact edit before sending it, never the bearer key. An app restart
    // or lost reply must replay the same mutation against the original form token.
    var profileChange = prefs.getString(PROFILE_EDIT, null)?.let { JSONObject(it) }
    if (desired != null) {
      val pending = profileChange
      if (pending != null && desired.keys().asSequence().any { desired.opt(it) != pending.opt(it) }) {
        error("Sync your previous preference edit before saving another change.")
      }
      if (pending == null) {
        profileChange = desired.put("mutationId", java.util.UUID.randomUUID().toString())
        prefs.commitJournal("Unable to store your pending preference edit.") { edit ->
          edit.putString(PROFILE_EDIT, profileChange.toString())
        }
        updates.value++
      }
    }
    var conflict = false
    var separated = 0
    var missingDeleteTarget = false
    val owner = id(key)
    while (true) {
      val changes = pendingWrites(prefs, timing)
      val entries = JSONArray()
      val removed = JSONArray()
      val removalReceipts = JSONObject()
      val flagged = JSONArray()
      for ((id, change) in changes) {
        if (change.action == "remove") {
          removed.put(id)
          if (change.deleteToken != null) removalReceipts.put(id, change.deleteToken)
        }
        else {
          entries.put(JSONObject(requireNotNull(change.raw)))
          if (change.action == "flag") flagged.put(id)
        }
      }
      val body = JSONObject().put("entries", entries).put("removed", removed).put("flagged", flagged)
        .put("legacyDeleteTokens", removalReceipts).put("profile", profileChange)
      val cursor = prefs.getLong("cursor", -1)
      val token = prefs.getString("syncToken", null)
      val requestFull = prefs.getInt("syncFormat", 0) != 4 || cursor < 0 || token == null
      val url = if (requestFull) URL else "$URL&since=$cursor&syncToken=$token"
      val request = Request.Builder().url(url).header("Authorization", "Bearer $key")
        .post(body.toString().toRequestBody("application/json".toMediaType())).build()
      val response = try {
        client.newCall(request).execute().use { reply ->
          if (reply.code == 409) {
            val problem = JSONObject(reply.body.string())
            check(problem.optInt("format") == 4) { "Update the lesson server before opening this record." }
            val id = problem.getString("lessonId")
            val sent = changes[id]
            check(sent != null && sent.action != "remove") {
              "Two lessons conflict. Pending work is still on this phone."
            }
            val replacement = problem.optString("replacementId").ifEmpty { null }
            separateCollision(prefs, owner, id, sent, replacement)
            if (replacement != null) separated++
            return@use null
          }
          check(reply.isSuccessful) {
            when (reply.code) {
              401 -> "The learner key was not recognized."
              422 -> "The server could not read this record. Check that the server is up to date."
              else -> "The record server could not confirm this save. Try again."
            }
          }
          JSONObject(reply.body.string())
        }
      } catch (e: IOException) { throw IllegalStateException("Cannot reach the record server. This phone keeps its pending work.", e) }
      if (response == null) continue
      check(response.optInt("format") == 4) { "Update the lesson server before opening this record." }
      conflict = conflict || (profileChange != null && !response.optBoolean("profileAccepted"))
      val refused = response.getJSONArray("unconfirmedRemovals")
      val receipts = response.getJSONObject("legacyDeleteTokens")
      missingDeleteTarget = missingDeleteTarget || (0 until refused.length()).any { !receipts.has(refused.getString(it)) }
      timing.timed({ responseApplyNanos += it }) {
        applySync(prefs, owner, response, changes, requestFull, profileChange != null, timing)
      }
      profileChange = null
      if (index(prefs, timing).pending == 0) break
    }
    val notices = buildList {
      if (conflict) add(STALE_PROFILE)
      if (separated > 0) add("Two different reports used the same ID. Review the separate lessons in history.")
      if (!prefs.getStringSet(UNCONFIRMED_REMOVALS, emptySet()).isNullOrEmpty())
        add("An older deletion could not be confirmed. Nothing was removed for that request. Review history before deleting the intended lesson.")
      else if (missingDeleteTarget) add("This phone discarded its local copy. There was no confirmed server lesson to remove for that request.")
    }
    prefs.edit { putString("syncNotice", notices.joinToString(" ").ifEmpty { null }) }
    updates.value++
    if (conflict && desired != null) error(STALE_PROFILE)
  }

  @Synchronized internal fun applySync(prefs: SharedPreferences, owner: String, response: JSONObject,
                                      uploaded: Map<String, PendingWrite>, requestedFull: Boolean, sentProfile: Boolean = false,
                                      timing: JournalTiming? = null) {
    val tokens = response.getJSONObject("legacyDeleteTokens")
    val refused = response.getJSONArray("unconfirmedRemovals")
    val needsReview = prefs.getStringSet(UNCONFIRMED_REMOVALS, emptySet()).orEmpty().toMutableSet()
    val acknowledged = uploaded.filter { (id, change) -> change.matches(prefs, id) }.keys
    val full = response.optBoolean("fullSnapshot", requestedFull)
    var rebuild = full
    try {
      prefs.commitJournal("Unable to save the restored record on this phone.", timing) { edit ->
        fun hasLocalChange(id: String) = pending(prefs, id) && id !in acknowledged
        if (full) {
          // Rebuild confirmed entries and flags from the same snapshot. Leave unsent edits in place.
          for (item in index(prefs, timing).history) if (!hasLocalChange(item.id)) edit.removeEntry(item.id)
        }
        acknowledged.forEach { edit.clearWrite(it) }
        for (i in 0 until refused.length()) {
          val id = refused.getString(i)
          if (id in acknowledged && uploaded[id]?.action == "remove" && tokens.has(id)) needsReview.add(id)
        }
        val saved = response.getJSONArray("entries")
        for (i in 0 until saved.length()) {
          val entry = saved.getJSONObject(i)
          val id = entry.getString("lessonId")
          if (!hasLocalChange(id)) {
            if (!rebuild && prefs.getLong("started:$id", Long.MIN_VALUE) != entry.getLong("started")) rebuild = true
            edit.storeEntry(id, entry)
            if (id.startsWith("legacy-")) edit.putString("deleteToken:$id", tokens.getString(id))
          }
        }
        val flags = response.getJSONArray("flagged")
        for (i in 0 until flags.length()) {
          val id = flags.getString(i)
          if (!hasLocalChange(id)) edit.putBoolean("flag:$id", true)
        }
        val gone = response.getJSONArray("removed")
        for (i in 0 until gone.length()) {
          val id = gone.getString(i)
          edit.removeEntry(id).clearWrite(id)
        }
        val uncertain = response.getJSONArray("reviewDeleted")
        for (i in 0 until uncertain.length()) {
          val id = uncertain.getString(i)
          needsReview.remove(id)
          if (prefs.getString("pending:$id", null) in setOf("save", "flag")) edit.holdForReview(prefs, owner, id)
          edit.removeEntry(id).clearWrite(id)
        }
        if (needsReview.isEmpty()) edit.remove(UNCONFIRMED_REMOVALS) else edit.putStringSet(UNCONFIRMED_REMOVALS, needsReview)
        if (sentProfile) edit.remove(PROFILE_EDIT)
        edit.putString("profile", response.optJSONObject("profile")?.toString())
        if (response.has("cursor")) edit.putLong("cursor", response.getLong("cursor")) else edit.remove("cursor")
        edit.putString("syncToken", if (response.has("syncToken")) response.getString("syncToken") else null)
        edit.putInt("syncFormat", 4)
        if (gone.length() > 0 || uncertain.length() > 0) rebuild = true
      }
    } catch (e: Exception) {
      // SharedPreferences may have applied the in-memory edit before a disk write failed.
      indexedJournal = null
      throw e
    }
    if (rebuild) indexedJournal = null
    else if (indexedJournal === prefs && acknowledged.isNotEmpty()) timing.timed({ indexNanos += it }) {
      pendingIds.removeAll(acknowledged)
      cachedIndex = cachedIndex.copy(pending = pendingIds.size)
    }
  }
}
