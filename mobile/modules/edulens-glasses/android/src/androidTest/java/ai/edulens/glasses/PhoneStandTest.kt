package ai.edulens.glasses

import android.Manifest
import android.content.Intent
import android.graphics.Bitmap
import android.os.Handler
import android.os.Looper
import android.view.PixelCopy
import android.view.SurfaceView
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.util.concurrent.Callable
import java.util.concurrent.FutureTask
import kotlinx.coroutines.delay
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Assert.*
import org.junit.Assume.assumeNotNull
import org.junit.Test
import org.junit.runner.RunWith

/** Uses the emulator rear camera, the shipping activity, and a real paired FastAPI/SQLite server. */
@RunWith(AndroidJUnit4::class)
class PhoneStandTest {
  private val instrumentation = InstrumentationRegistry.getInstrumentation()
  private fun <T> ui(action: () -> T): T {
    val result = FutureTask(Callable { action() })
    instrumentation.runOnMainSync(result)
    return result.get()
  }
  private fun views(root: View): Sequence<View> = sequence {
    yield(root)
    if (root is ViewGroup) for (i in 0 until root.childCount) yieldAll(views(root.getChildAt(i)))
  }

  @Test fun cameraToRestoredReport() = runBlocking {
    val key = InstrumentationRegistry.getArguments().getString("phoneStandKey")
    assumeNotNull(key)
    val ctx = instrumentation.targetContext
    instrumentation.uiAutomation.grantRuntimePermission(ctx.packageName, Manifest.permission.CAMERA)
    LearningRecord.open(ctx, key!!)
    val journal = requireNotNull(LearningRecord.selected(ctx))
    assertTrue("Use a fresh synthetic learner key", LearningRecord.reports(journal).isEmpty())
    val before = System.currentTimeMillis() - 7 * 86400000L
    val previous = FractionCheck(0, "matched", reasoningStatus = "valid")
    LearningRecord.save(journal, LessonReport(before, 40, 3, 3, 0, "equivalent_fractions", check = previous))
    LearningRecord.refresh(ctx)

    val activity = instrumentation.startActivitySync(Intent(ctx, PhoneStandActivity::class.java)
      .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) as PhoneStandActivity
    try {
      val all = ui { views(activity.window.decorView).toList() }
      val field = all.filterIsInstance<EditText>().single()
      val send = all.filterIsInstance<Button>().single { it.text == "Send" }
      val status = all.filterIsInstance<TextView>().first { it.text.startsWith("Point the rear camera") || it.text.startsWith("Camera on.") }
      suspend fun waitFor(check: () -> Boolean) = withTimeout(20000) { while (!ui(check)) delay(50) }
      waitFor { send.isEnabled }
      val preview = all.filterIsInstance<SurfaceView>().single()
      waitFor { preview.isShown && preview.width > 0 && preview.height > 0 && preview.holder.surface.isValid }
      val bitmap = Bitmap.createBitmap(32, 32, Bitmap.Config.ARGB_8888)
      val copied = CompletableDeferred<Int>()
      ui { PixelCopy.request(preview, bitmap, { copied.complete(it) }, Handler(Looper.getMainLooper())) }
      assertEquals("Camera frame available in viewfinder", PixelCopy.SUCCESS, withTimeout(5000) { copied.await() })
      suspend fun turn(question: String, expected: String) {
        ui { field.setText(question); send.performClick() }
        waitFor { expected in status.text }
      }
      turn("my turn", "five sixths")
      turn("fifteen", "How did you work it out?")
      turn("I tripled both numbers", "Your answer and method matched.")
      turn("This is a quiz", "pause tutoring")
      ui { field.setText("End the lesson."); send.performClick() }
      waitFor { activity.isDestroyed && !preview.holder.surface.isValid }
      assertEquals(2, LearningRecord.reports(journal).size)
    } finally {
      ui { if (!activity.isFinishing) activity.finish() }
    }
    withTimeout(10000) { while (LearningRecord.reports(journal).size < 2) delay(50) }
    LearningRecord.refresh(ctx)
    LearningRecord.close(ctx)
    LearningRecord.open(ctx, key)
    val latest = LearningRecord.reports(requireNotNull(LearningRecord.selected(ctx))).first()
    assertFalse(LearningRecord.pending(journal, latest.started))
    assertEquals("phone_stand", latest.source)
    assertEquals(7, latest.check?.elapsedDays)
    assertEquals("matched", latest.check?.result)
    assertEquals("valid", latest.check?.reasoningStatus)
    assertEquals(4, latest.questions)
    LearningRecord.close(ctx)
  }
}
