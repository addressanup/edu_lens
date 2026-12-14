package ai.edulens.glasses

import android.content.Context
import android.app.Activity
import android.content.SharedPreferences
import androidx.core.net.toUri
import android.content.Intent
import expo.modules.kotlin.activityresult.AppContextActivityResultContract
import expo.modules.kotlin.activityresult.AppContextActivityResultLauncher
import expo.modules.kotlin.functions.Coroutine
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition
import kotlinx.coroutines.*

private class SaveReport : AppContextActivityResultContract<String, String?> {
  override fun createIntent(context: Context, input: String) =
    Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("application/json").putExtra(Intent.EXTRA_TITLE, input)
  override fun parseResult(input: String, resultCode: Int, intent: Intent?) =
    intent?.data?.toString()?.takeIf { resultCode == Activity.RESULT_OK }
}

class EduLensGlassesModule : Module() {
  private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
  private val context get() = requireNotNull(appContext.reactContext).applicationContext
  private val practice by lazy { practiceCatalog(context) }
  private val checks by lazy { fractionChecks(context) }
  private lateinit var saveReport: AppContextActivityResultLauncher<String, String?>
  private val wearable: WearableControls = BuildWearableControls({ context }, scope, { sendEvent("onChange") }) { message ->
    sendEvent("onRegistrationError", mapOf("message" to message))
  }

  override fun definition() = ModuleDefinition {
    Name("EduLensGlasses")
    Events("onChange", "onRegistrationError")
    RegisterActivityContracts {
      wearable.registerContracts(this)
      saveReport = registerForActivityResult(SaveReport())
    }
    OnCreate { scope.launch { LearningRecord.updates.collect { sendEvent("onChange") } } }
    AsyncFunction("getStatus") Coroutine { browseHistory: Boolean, selectedId: String? ->
      withContext(Dispatchers.Main.immediate) {
        val wearableStatus = wearable.status()
        val prefs = settings(context)
        val state = wearable.state
        val selection = LearningRecord.selection(context)
        val record = selection.record
        val reports = withContext(Dispatchers.IO) {
          val index = record?.let(LearningRecord::index)
          val history = index?.history.orEmpty()
          val latest = if (record == null) LessonReport.read(prefs) else history.firstOrNull()?.let { LearningRecord.report(record, it.id) }
          val selected = if (record != null && selectedId != null && selectedId != latest?.lessonId)
            LearningRecord.report(record, selectedId) else null
          mapOf<String, Any?>(
            "recordSession" to selection.session,
            "unresolved" to record?.let { prefs ->
              LearningRecord.unresolved(prefs).map { report ->
                reportView(report, null) + ("flagged" to LearningRecord.unresolvedFlagged(prefs, report.lessonId))
              }
            }.orEmpty(),
            "report" to latest?.let { reportView(it, record) + ("displayVersion" to it.displayVersion(selection.session)) },
            "selectedReport" to selected?.let { reportView(it, record) + ("displayVersion" to it.displayVersion(selection.session)) },
            "hasEarlier" to (history.size > 1),
            "history" to if (browseHistory && record != null) historyView(history, record) else emptyList<Map<String, Any>>(),
            "pendingChanges" to ((index?.pending ?: 0) + if (record?.contains("pendingProfile") == true) 1 else 0),
          )
        }
        val status = mapOf(
          "phoneOnly" to BuildConfig.EDULENS_PHONE_ONLY,
          "phase" to state.phase, "questions" to state.questions, "answers" to state.answers, "cues" to state.cues,
          "issue" to listOfNotNull(
            state.issue,
            if (record?.getBoolean("needsRecovery", false) == true) "An older report could not be read. Keep this phone’s data for recovery." else null,
            record?.getString("syncNotice", null)
          ).filter { it.isNotBlank() }.joinToString(" "),
          "profile" to record?.let { LearningRecord.profile(it) }?.let { profile ->
            listOf("stage", "goal", "language", "support").associateWith { profile.getString(it) } +
              mapOf("revision" to profile.optInt("revision"), "versionToken" to profile.opt("versionToken"))
          },
          "recordOpen" to (record != null), "recordConnected" to selection.connected,
        ) + wearableStatus + reports
        check(selection.session == LearningRecord.selection(context).session) { "The learner changed. Refresh the record." }
        status
      }
    }
    AsyncFunction("openRecord") Coroutine { key: String ->
      check(wearable.state.phase == "off") { "Turn off hands-free mode before choosing a learner." }
      LearningRecord.open(context, key)
      sendEvent("onChange")
    }
    AsyncFunction("closeRecord") Coroutine { ->
      check(wearable.state.phase == "off") { "Turn off hands-free mode before switching learners." }
      LearningRecord.close(context)
      sendEvent("onChange")
    }
    AsyncFunction("setLearnerProfile") Coroutine { stage: String, goal: String, support: String, revision: Int, versionToken: String?, session: String ->
      check(wearable.state.phase == "off") { "Turn off hands-free mode to edit learner preferences." }
      LearningRecord.setProfile(context, stage, goal, support, revision, versionToken, session)
    }
    AsyncFunction("syncRecord") Coroutine { -> LearningRecord.refresh(context) }
    AsyncFunction("resolveReport") Coroutine { lessonId: String, keepSeparate: Boolean, session: String ->
      check(LearningRecord.resolve(context, session, lessonId, keepSeparate)) { "This copy was already reviewed." }
      sendEvent("onChange")
      LearningRecord.syncPending(context)
    }
    AsyncFunction("flagReport") Coroutine { lessonId: String, session: String, version: String ->
      LearningRecord.withDisplayedReport(context, session, lessonId, version) { record, _ ->
        LearningRecord.flag(checkNotNull(record) { "Open the learner record." }, lessonId)
      }
      sendEvent("onChange")
      if (LearningRecord.signedIn()) LearningRecord.refresh(context)
    }
    AsyncFunction("deleteReport") Coroutine { lessonId: String, session: String, version: String ->
      LearningRecord.withDisplayedReport(context, session, lessonId, version) { record, _ ->
        if (record == null) check(LessonReport.delete(settings(context), lessonId)) { "This lesson is no longer available." }
        else LearningRecord.delete(record, lessonId)
      }
      sendEvent("onChange")
      if (LearningRecord.signedIn()) LearningRecord.refresh(context)
    }
    AsyncFunction("exportReport") Coroutine { lessonId: String, session: String, version: String ->
      LearningRecord.withDisplayedReport(context, session, lessonId, version) { _, _ -> Unit }
      val uri = saveReport.launch("edulens-home-practice-$lessonId.json") ?: return@Coroutine
      LearningRecord.withDisplayedReport(context, session, lessonId, version) { record, report ->
        val data = org.json.JSONObject(reportView(report, record)).put("kind", "EduLens home practice")
        requireNotNull(context.contentResolver.openOutputStream(uri.toUri(), "wt")).bufferedWriter().use { it.write(data.toString(2)) }
      }
    }
    AsyncFunction("register") Coroutine { -> withContext(Dispatchers.Main.immediate) {
      wearable.register(appContext.currentActivity)
    } }
    AsyncFunction("allow") Coroutine { name: String -> withContext(Dispatchers.Main.immediate) {
      wearable.allow(name)
    } }
    AsyncFunction("setTutorName") Coroutine { input: String -> withContext(Dispatchers.Main.immediate) {
      wearable.setTutorName(input)
    } }
    AsyncFunction("configure") { output: String, visuals: Boolean -> wearable.configure(output, visuals) }
    AsyncFunction("startPhoneStand") Coroutine { -> withContext(Dispatchers.Main.immediate) {
      check(wearable.state.phase == "off") { "End the glasses lesson first." }
      requireNotNull(appContext.currentActivity).startActivity(Intent(context, PhoneStandActivity::class.java))
    } }
    AsyncFunction("setEnabled") Coroutine { enabled: Boolean -> withContext(Dispatchers.Main.immediate) {
      wearable.setEnabled(enabled)
    } }
    OnDestroy {
      wearable.close()
      scope.cancel()
    }
  }

  // Only parse the tied rows. Browsing a large history normally needs just its index.
  private fun historyView(history: List<HistoryItem>, record: SharedPreferences) = history.mapIndexed { i, item ->
    val summary = mapOf("id" to item.id, "started" to item.started)
    if (history.getOrNull(i - 1)?.started == item.started || history.getOrNull(i + 1)?.started == item.started) {
      val detail = LearningRecord.report(record, item.id)
      summary + mapOf("seconds" to detail?.seconds, "source" to detail?.source)
    } else summary
  }

  private fun checkView(check: FractionCheck) = checks[check.item]?.let { item ->
    mapOf("question" to item.getString("display"), "result" to check.result, "responded" to check.responded,
      "reasoningStatus" to check.reasoningStatus,
      "elapsedDays" to check.elapsedDays, "gap" to check.gap, "comparison" to check.comparison)
  }

  private fun reportView(report: LessonReport, record: SharedPreferences?) = mapOf(
    "lessonId" to report.lessonId, "displayed" to report.displayed, "heard" to report.heard,
    "source" to report.source, "started" to report.started, "seconds" to report.seconds, "questions" to report.questions,
    "answers" to report.answers, "cues" to report.cues, "guided" to report.guided,
    "pending" to (record != null && LearningRecord.pending(record, report.lessonId)),
    "flagged" to (record != null && LearningRecord.flagged(record, report.lessonId)),
    "check" to report.check?.let(::checkView), "attempts" to report.attempts.mapNotNull(::checkView),
    "practice" to practice.optJSONObject(report.practice.orEmpty())?.let { entry ->
      mapOf("topic" to entry.getString("topic"), "activity" to entry.getString("activity"))
    }
  )
}
