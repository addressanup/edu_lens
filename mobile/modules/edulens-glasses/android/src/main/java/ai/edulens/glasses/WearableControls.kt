package ai.edulens.glasses

import android.app.Activity
import android.content.Context
import expo.modules.kotlin.activityresult.AppContextActivityResultCaller

internal fun settings(context: Context) = context.getSharedPreferences("edulens-companion", Context.MODE_PRIVATE)

internal data class LessonStatus(val phase: String, val questions: Int = 0, val answers: Int = 0, val cues: Int = 0, val issue: String = "")

// Each build supplies the controls that back the Expo API.
internal interface WearableControls {
  val state: LessonStatus
  suspend fun registerContracts(caller: AppContextActivityResultCaller)
  suspend fun status(): Map<String, Any?>
  suspend fun register(activity: Activity?)
  suspend fun allow(name: String): Boolean
  fun setTutorName(input: String): String?
  fun configure(output: String, visuals: Boolean)
  suspend fun setEnabled(enabled: Boolean)
  fun close()
}
