package ai.edulens.glasses

import android.app.Activity
import android.content.Context
import android.content.Intent
import androidx.core.content.edit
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
import expo.modules.kotlin.activityresult.AppContextActivityResultCaller
import expo.modules.kotlin.activityresult.AppContextActivityResultContract
import expo.modules.kotlin.activityresult.AppContextActivityResultLauncher
import kotlinx.coroutines.*

private class GlassesPermission : AppContextActivityResultContract<String, Boolean> {
  private val contract = Wearables.RequestPermissionContract()
  override fun createIntent(context: Context, input: String): Intent =
    contract.createIntent(context, if (input == "camera") Permission.CAMERA else Permission.MICROPHONE)
  override fun parseResult(input: String, resultCode: Int, intent: Intent?) =
    contract.parseResult(resultCode, intent).getOrNull() == PermissionStatus.Granted
}

internal class BuildWearableControls(
  private val applicationContext: () -> Context,
  private val scope: CoroutineScope,
  private val changed: () -> Unit,
  private val registrationError: (String) -> Unit
) : WearableControls {
  private val context get() = applicationContext()
  private val selector by lazy { AutoDeviceSelector() }
  private lateinit var launcher: AppContextActivityResultLauncher<String, Boolean>
  private var initialized = false
  private var routeManager: AudioManager? = null
  private val routes = object : AudioDeviceCallback() {
    override fun onAudioDevicesAdded(added: Array<AudioDeviceInfo>) { changed() }
    override fun onAudioDevicesRemoved(removed: Array<AudioDeviceInfo>) { changed() }
  }

  override val state: LessonStatus
    get() = LessonService.current.value.let { it.copy(issue = it.issue.ifEmpty { LessonService.issue }) }

  override suspend fun registerContracts(caller: AppContextActivityResultCaller) {
    launcher = caller.registerForActivityResult(GlassesPermission())
  }

  override suspend fun status(): Map<String, Any?> {
    val nearby = android.os.Build.VERSION.SDK_INT < 31 ||
      context.checkSelfPermission(android.Manifest.permission.BLUETOOTH_CONNECT) == android.content.pm.PackageManager.PERMISSION_GRANTED
    if (nearby) initialize()
    val registered = nearby && Wearables.registrationState.value == RegistrationState.REGISTERED
    val id = if (registered) selector.activeDevice() else null
    val prefs = settings(context)
    val paired = id != null && prefs.getString("device", null) == id.identifier
    return mapOf(
      "registered" to registered, "available" to (id != null),
      "deviceName" to id?.let { Wearables.devicesMetadata[it]?.value?.name }.orEmpty(),
      "registering" to (nearby && Wearables.registrationState.value == RegistrationState.REGISTERING),
      "display" to (id != null && Wearables.devicesMetadata[id]?.value?.isDisplayCapable() == true),
      "camera" to (id != null && allowed(Permission.CAMERA)),
      "mic" to (id != null && allowed(Permission.MICROPHONE)),
      "outputs" to (if (nearby) glassesOutputs(context) else emptyList()).map { mapOf("id" to it.address, "name" to it.productName.toString()) },
      "output" to if (paired) prefs.getString("output", "") else "", "visuals" to prefs.getBoolean("visuals", true),
      "tutorName" to TutorCallName.saved(prefs).value,
    )
  }

  override suspend fun register(activity: Activity?) {
    initialize()
    Wearables.startRegistration(requireNotNull(activity))
  }

  override suspend fun allow(name: String): Boolean {
    require(name in setOf("camera", "mic"))
    return launcher.launch(name)
  }

  override fun setTutorName(input: String): String? {
    val name = TutorCallName.parse(input) ?: return null
    val prefs = settings(context)
    if (name.value != TutorCallName.saved(prefs).value) {
      check(LessonService.current.value.phase == "off") { "Disable hands-free mode before changing the tutor name." }
      prefs.edit { putString(TutorCallName.KEY, name.value) }
      changed()
    }
    return name.value
  }

  override fun configure(output: String, visuals: Boolean) {
    check(LessonService.current.value.phase == "off") { "Disable hands-free mode before changing settings." }
    val device = checkNotNull(selector.activeDevice()) { "Reconnect the glasses before choosing their speakers." }
    check(output.isEmpty() || glassesOutputs(context).any { it.address == output }) { "Reconnect that glasses audio output." }
    settings(context).edit { putString("device", device.identifier).putString("output", output).putBoolean("visuals", visuals) }
    changed()
  }

  override suspend fun setEnabled(enabled: Boolean) {
    if (enabled) {
      initialize()
      check(allowed(Permission.CAMERA) && allowed(Permission.MICROPHONE)) { "Allow the glasses camera and microphone in Meta AI." }
      check(selector.activeDevice()?.identifier == settings(context).getString("device", "")) { "Select the audio output for this pair of glasses." }
      check(glassesOutputs(context).any { it.address == settings(context).getString("output", "") }) { "Select the glasses audio output." }
      LessonService.enable(context)
    } else LessonService.disable(context)
  }

  override fun close() {
    routeManager?.unregisterAudioDeviceCallback(routes)
    routeManager = null
  }

  private suspend fun allowed(permission: Permission) = Wearables.checkPermissionStatus(permission).getOrNull() == PermissionStatus.Granted

  private fun initialize() {
    if (initialized) return
    val result = Wearables.initialize(context)
    if (result.errorOrNull() != WearablesError.ALREADY_INITIALIZED) result.getOrThrow()
    initialized = true
    routeManager = context.getSystemService(AudioManager::class.java).also {
      it.registerAudioDeviceCallback(routes, Handler(Looper.getMainLooper()))
    }
    scope.launch { Wearables.registrationState.collect { changed() } }
    scope.launch { selector.activeDeviceFlow().collect { changed() } }
    scope.launch { LessonService.current.collect { changed() } }
    scope.launch { Wearables.registrationErrorStream.collect { registrationError(it.description) } }
  }
}
