package ai.edulens.glasses

import android.app.Activity
import android.content.Context
import expo.modules.kotlin.activityresult.AppContextActivityResultCaller
import kotlinx.coroutines.CoroutineScope

@Suppress("UNUSED_PARAMETER")
internal class BuildWearableControls(
  applicationContext: () -> Context,
  scope: CoroutineScope,
  changed: () -> Unit,
  registrationError: (String) -> Unit
) : WearableControls {
  override val state = LessonStatus("off")

  override suspend fun status() = mapOf(
    "registered" to false, "registering" to false, "available" to false,
    "deviceName" to "", "display" to false, "camera" to false, "mic" to false,
    "outputs" to emptyList<Map<String, String>>(), "output" to "",
    "visuals" to false, "tutorName" to "EduLens"
  )

  override suspend fun registerContracts(caller: AppContextActivityResultCaller) {}
  override suspend fun register(activity: Activity?): Unit = unavailable()
  override suspend fun allow(name: String): Boolean = unavailable()
  override fun setTutorName(input: String): String? = unavailable()
  override fun configure(output: String, visuals: Boolean): Unit = unavailable()
  override suspend fun setEnabled(enabled: Boolean) {
    if (enabled) unavailable()
  }
  override fun close() {}

  private fun unavailable(): Nothing = error("Glasses are unavailable in this phone-stand-only build.")
}
