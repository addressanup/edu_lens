package ai.edulens.glasses

import android.content.Context
import android.app.Activity
import android.content.SharedPreferences
import android.net.Uri
import android.content.Intent
import android.media.AudioDeviceCallback
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.os.Handler
import android.os.Looper
import com.meta.wearable.dat.core.Wearables
import com.meta.wearable.dat.core.selectors.AutoDeviceSelector
import com.meta.wearable.dat.core.types.Permission
import com.meta.wearable.dat.core.types.PermissionStatus
import com.meta.wearable.dat.core.types.RegistrationState
import com.meta.wearable.dat.core.types.WearablesError
import expo.modules.kotlin.activityresult.AppContextActivityResultContract
import expo.modules.kotlin.activityresult.AppContextActivityResultLauncher
import expo.modules.kotlin.functions.Coroutine
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition
import kotlinx.coroutines.*

private class GlassesPermission : AppContextActivityResultContract<String, Boolean> {
  private val contract = Wearables.RequestPermissionContract()
  override fun createIntent(context: Context, input: String): Intent =
    contract.createIntent(context, if (input == "camera") Permission.CAMERA else Permission.MICROPHONE)
  override fun parseResult(input: String, resultCode: Int, intent: Intent?) =
    contract.parseResult(resultCode, intent).getOrNull() == PermissionStatus.Granted
}

private class SaveReport : AppContextActivityResultContract<String, String?> {
  override fun createIntent(context: Context, input: String) =
    Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("application/json").putExtra(Intent.EXTRA_TITLE, input)
  override fun parseResult(input: String, resultCode: Int, intent: Intent?) =
    intent?.data?.toString()?.takeIf { resultCode == Activity.RESULT_OK }
}

class EduLensGlassesModule : Module() {
  private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
  private val selector by lazy { AutoDeviceSelector() }
  private val context get() = requireNotNull(appContext.reactContext).applicationContext
  private val practice by lazy { practiceCatalog(context) }
  private val checks by lazy { fractionChecks(context) }
  private lateinit var launcher: AppContextActivityResultLauncher<String, Boolean>
  private lateinit var saveReport: AppContextActivityResultLauncher<String, String?>
  private var initialized = false
  private val routes = object : AudioDeviceCallback() {
    override fun onAudioDevicesAdded(added: Array<AudioDeviceInfo>) { sendEvent("onChange") }
    override fun onAudioDevicesRemoved(removed: Array<AudioDeviceInfo>) { sendEvent("onChange") }
  }

  override fun definition() = ModuleDefinition {
    Name("EduLensGlasses")
    Events("onChange", "onRegistrationError")
    RegisterActivityContracts {
      launcher = registerForActivityResult(GlassesPermission())
      saveReport = registerForActivityResult(SaveReport())
    }
    OnCreate { scope.launch { LearningRecord.updates.collect { sendEvent("onChange") } } }
    AsyncFunction("getStatus") Coroutine { browseHistory: Boolean, selectedDate: Double? ->
      withContext(Dispatchers.Main.immediate) {
        val nearby = android.os.Build.VERSION.SDK_INT < 31 ||
          context.checkSelfPermission(android.Manifest.permission.BLUETOOTH_CONNECT) == android.content.pm.PackageManager.PERMISSION_GRANTED
        if (nearby) initialize()
        val registered = nearby && Wearables.registrationState.value == RegistrationState.REGISTERED
        val id = if (registered) selector.activeDevice() else null
        val prefs = settings(context)
        val paired = id != null && prefs.getString("device", null) == id.identifier
        val state = LessonService.current.value
        val record = LearningRecord.selected(context)
        val reports = withContext(Dispatchers.IO) {
          val index = record?.let(LearningRecord::index)
          val dates = index?.dates.orEmpty()
          val latest = if (record == null) LessonReport.read(prefs) else dates.firstOrNull()?.let { LearningRecord.report(record, it) }
          val selected = if (record != null && selectedDate != null && selectedDate.toLong() != latest?.started)
            LearningRecord.report(record, selectedDate.toLong()) else null
          mapOf(
            "report" to latest?.let { reportView(it, record) },
            "selectedReport" to selected?.let { reportView(it, record) },
            "hasEarlier" to (dates.size > 1),
            "historyDates" to if (browseHistory) dates else emptyList<Long>(),
            "pendingChanges" to (index?.pending ?: 0),
          )
        }
        mapOf(
          "registered" to registered, "available" to (id != null),
          "deviceName" to id?.let { Wearables.devicesMetadata[it]?.value?.name }.orEmpty(),
          "registering" to (nearby && Wearables.registrationState.value == RegistrationState.REGISTERING),
          "display" to (id != null && Wearables.devicesMetadata[id]?.value?.isDisplayCapable() == true),
          "camera" to (id != null && allowed(Permission.CAMERA)),
          "mic" to (id != null && allowed(Permission.MICROPHONE)),
          "outputs" to (if (nearby) glassesOutputs(context) else emptyList()).map { mapOf("id" to it.address, "name" to it.productName.toString()) },
          "output" to if (paired) prefs.getString("output", "") else "", "visuals" to prefs.getBoolean("visuals", true),
          "tutorName" to TutorCallName.saved(prefs).value,
          "phase" to state.phase, "questions" to state.questions, "answers" to state.answers, "cues" to state.cues,
          "issue" to state.issue.ifEmpty { LessonService.issue },
          "profile" to record?.let { LearningRecord.profile(it) }?.let { profile ->
            listOf("stage", "goal", "language", "support").associateWith { profile.getString(it) } + ("revision" to profile.optInt("revision"))
          },
          "recordOpen" to (record != null), "recordConnected" to LearningRecord.signedIn(),
        ) + reports
      }
    }
    AsyncFunction("openRecord") Coroutine { key: String ->
      check(LessonService.current.value.phase == "off") { "Turn off hands-free mode before choosing a learner." }
      LearningRecord.open(context, key)
    }
    AsyncFunction("closeRecord") Coroutine { ->
      check(LessonService.current.value.phase == "off") { "Turn off hands-free mode before switching learners." }
      LearningRecord.close(context)
    }
    AsyncFunction("setLearnerProfile") Coroutine { stage: String, goal: String, support: String, revision: Int ->
      check(LessonService.current.value.phase == "off") { "Turn off hands-free mode to edit learner preferences." }
      LearningRecord.setProfile(context, stage, goal, support, revision)
    }
    AsyncFunction("syncRecord") Coroutine { -> LearningRecord.refresh(context) }
    AsyncFunction("flagReport") Coroutine { started: Double ->
      val record = checkNotNull(LearningRecord.selected(context)) { "Open the learner record." }
      LearningRecord.flag(record, started.toLong())
      sendEvent("onChange")
      if (LearningRecord.signedIn()) LearningRecord.refresh(context)
    }
    AsyncFunction("deleteReport") Coroutine { started: Double ->
      val record = LearningRecord.selected(context)
      if (record == null) LessonReport.delete(settings(context), started.toLong()) else LearningRecord.delete(record, started.toLong())
      sendEvent("onChange")
      if (record != null && LearningRecord.signedIn()) LearningRecord.refresh(context)
    }
    AsyncFunction("exportReport") Coroutine { started: Double ->
      val record = LearningRecord.selected(context)
      val report = (if (record != null) LearningRecord.report(record, started.toLong())
        else LessonReport.read(settings(context))?.takeIf { it.started == started.toLong() }) ?: return@Coroutine
      val data = org.json.JSONObject(reportView(report, record)).put("kind", "EduLens home practice")
      val filename = "edulens-home-practice-${report.started}.json"
      val uri = saveReport.launch(filename) ?: return@Coroutine
      withContext(Dispatchers.IO) {
        requireNotNull(context.contentResolver.openOutputStream(Uri.parse(uri), "wt")).bufferedWriter().use { it.write(data.toString(2)) }
      }
    }
    AsyncFunction("register") Coroutine { -> withContext(Dispatchers.Main.immediate) {
      initialize(); Wearables.startRegistration(requireNotNull(appContext.currentActivity))
    } }
    AsyncFunction("allow") Coroutine { name: String -> withContext(Dispatchers.Main.immediate) {
      require(name in setOf("camera", "mic")); launcher.launch(name)
    } }
    AsyncFunction("setTutorName") Coroutine { input: String -> withContext(Dispatchers.Main.immediate) {
      val name = TutorCallName.parse(input) ?: return@withContext null
      val prefs = settings(context)
      if (name.value != TutorCallName.saved(prefs).value) {
        check(LessonService.current.value.phase == "off") { "Disable hands-free mode before changing the tutor name." }
        prefs.edit().putString(TutorCallName.KEY, name.value).apply()
        sendEvent("onChange")
      }
      name.value
    } }
    AsyncFunction("configure") { output: String, visuals: Boolean ->
      check(LessonService.current.value.phase == "off") { "Disable hands-free mode before changing settings." }
      val device = checkNotNull(selector.activeDevice()) { "Reconnect the glasses before choosing their speakers." }
      check(output.isEmpty() || glassesOutputs(context).any { it.address == output }) { "Reconnect that glasses audio output." }
      settings(context).edit().putString("device", device.identifier).putString("output", output).putBoolean("visuals", visuals).apply()
      sendEvent("onChange")
    }
    AsyncFunction("startPhoneStand") Coroutine { -> withContext(Dispatchers.Main.immediate) {
      check(LessonService.current.value.phase == "off") { "End the glasses lesson first." }
      requireNotNull(appContext.currentActivity).startActivity(Intent(context, PhoneStandActivity::class.java))
    } }
    AsyncFunction("setEnabled") Coroutine { enabled: Boolean -> withContext(Dispatchers.Main.immediate) {
      if (enabled) {
        initialize()
        check(allowed(Permission.CAMERA) && allowed(Permission.MICROPHONE)) { "Allow the glasses camera and microphone in Meta AI." }
        check(selector.activeDevice()?.identifier == settings(context).getString("device", "")) { "Select the audio output for this pair of glasses." }
        check(glassesOutputs(context).any { it.address == settings(context).getString("output", "") }) { "Select the glasses audio output." }
        LessonService.enable(context)
      } else LessonService.disable(context)
    } }
    OnDestroy {
      if (initialized) appContext.reactContext?.getSystemService(AudioManager::class.java)?.unregisterAudioDeviceCallback(routes)
      scope.cancel()
    }
  }

  private fun checkView(check: FractionCheck) = checks.optJSONObject(check.item)?.let { item ->
    mapOf("question" to item.getString("display"), "result" to check.result, "reasoningStatus" to check.reasoningStatus,
      "elapsedDays" to check.elapsedDays, "gap" to check.gap)
  }

  private fun reportView(report: LessonReport, record: SharedPreferences?) = mapOf(
    "source" to report.source, "started" to report.started, "seconds" to report.seconds, "questions" to report.questions,
    "answers" to report.answers, "cues" to report.cues, "guided" to report.guided,
    "pending" to (record != null && LearningRecord.pending(record, report.started)),
    "flagged" to (record != null && LearningRecord.flagged(record, report.started)),
    "check" to report.check?.let(::checkView), "attempts" to report.attempts.mapNotNull(::checkView),
    "practice" to practice.optJSONObject(report.practice.orEmpty())?.let { entry ->
      mapOf("topic" to entry.getString("topic"), "activity" to entry.getString("activity"))
    }
  )

  private suspend fun allowed(permission: Permission) = Wearables.checkPermissionStatus(permission).getOrNull() == PermissionStatus.Granted

  private fun initialize() {
    if (initialized) return
    val result = Wearables.initialize(context)
    if (result.errorOrNull() != WearablesError.ALREADY_INITIALIZED) result.getOrThrow()
    initialized = true
    context.getSystemService(AudioManager::class.java).registerAudioDeviceCallback(routes, Handler(Looper.getMainLooper()))
    scope.launch { Wearables.registrationState.collect { sendEvent("onChange") } }
    scope.launch { selector.activeDeviceFlow().collect { sendEvent("onChange") } }
    scope.launch { LessonService.current.collect { sendEvent("onChange") } }
    scope.launch { Wearables.registrationErrorStream.collect { sendEvent("onRegistrationError", mapOf("message" to it.description)) } }
  }
}
