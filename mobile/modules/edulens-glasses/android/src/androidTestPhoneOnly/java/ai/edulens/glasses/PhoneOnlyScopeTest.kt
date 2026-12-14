package ai.edulens.glasses

import android.content.ComponentName
import android.content.ContextWrapper
import android.content.Intent
import android.content.SharedPreferences
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import expo.modules.kotlin.activityresult.AppContextActivityResultCaller
import java.lang.reflect.Proxy
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class PhoneOnlyScopeTest {
  private val context get() = InstrumentationRegistry.getInstrumentation().targetContext

  @Test fun statusIgnoresRetainedGlassesSettings() = runBlocking {
    val settingsFile = "phone-only-test-settings"
    val isolated = object : ContextWrapper(context) {
      override fun getSharedPreferences(name: String, mode: Int): SharedPreferences =
        baseContext.getSharedPreferences(settingsFile, mode)
      override fun getSystemService(name: String): Any? = error("Phone-only status requested system service $name")
      override fun checkSelfPermission(permission: String): Int = error("Phone-only status checked $permission")
    }
    try {
      val prefs = settings(isolated)
      assertTrue(prefs.edit().putString("device", "old-pair").putString("output", "old-output")
        .putString("tutorName", "Old name").putBoolean("visuals", true).commit())
      val controls = BuildWearableControls({ isolated }, this, { fail("Unexpected device event") }, { fail(it) })
      assertTrue(BuildConfig.EDULENS_PHONE_ONLY)
      val status = controls.status()
      for (field in listOf("available", "registered", "registering", "camera", "mic", "display", "visuals")) {
        assertEquals(field, false, status[field])
      }
      assertEquals("", status["deviceName"])
      assertEquals("", status["output"])
      assertEquals(emptyList<Any>(), status["outputs"])
      assertEquals("EduLens", status["tutorName"])
      assertEquals(LessonStatus("off"), controls.state)
    } finally {
      context.deleteSharedPreferences(settingsFile)
    }
  }

  @Test fun directWearableRequestsCannotActivateCapture() = runBlocking {
    val controls = BuildWearableControls({ error("Unexpected context access") }, this, { fail("Unexpected event") }, { fail(it) })
    val callerType = AppContextActivityResultCaller::class.java
    val caller = Proxy.newProxyInstance(callerType.classLoader, arrayOf(callerType)) { _, _, _ ->
      error("Registered a wearable permission contract")
    } as AppContextActivityResultCaller
    controls.registerContracts(caller)

    suspend fun rejected(request: suspend () -> Unit) {
      try {
        request()
        fail("Wearable request succeeded")
      } catch (exception: IllegalStateException) {
        assertEquals("Glasses are unavailable in this phone-stand-only build.", exception.message)
      }
    }
    rejected { controls.register(null) }
    rejected { controls.allow("camera") }
    rejected { controls.allow("mic") }
    rejected { controls.configure("old-output", true) }
    rejected { controls.setTutorName("Rehearsal") }
    rejected { controls.setEnabled(true) }
    controls.setEnabled(false)
    controls.close()
    assertEquals(LessonStatus("off"), controls.state)
  }

  @Test fun phoneActivityIsAvailableAndGlassesCaptureIsAbsent() {
    val pm = context.packageManager
    val service = Intent().setComponent(ComponentName(context.packageName, "ai.edulens.glasses.LessonService"))
    assertNull(pm.resolveService(service, 0))
    assertNotNull(pm.resolveActivity(Intent(context, PhoneStandActivity::class.java), 0))

    for (name in listOf("com.meta.wearable.dat.core.Wearables", "ai.edulens.glasses.LessonService",
        "ai.edulens.glasses.WearableLesson", "ai.edulens.glasses.GlassesSpeaker")) {
      try {
        Class.forName(name, false, context.classLoader)
        fail("Rehearsal includes $name")
      } catch (_: ClassNotFoundException) {
        // The phone build has no wearable classes available to instantiate.
      }
    }
  }
}
