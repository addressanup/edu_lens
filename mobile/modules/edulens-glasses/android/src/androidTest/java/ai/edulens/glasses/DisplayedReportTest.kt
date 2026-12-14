package ai.edulens.glasses

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class DisplayedReportTest {
  @Test fun sameIdRestoredWithDifferentContentsInvalidatesAnOpenConfirmation() = runBlocking {
    val ctx = InstrumentationRegistry.getInstrumentation().targetContext
    val prefs = settings(ctx)
    val viewed = LessonReport(42, 30, 1, 1, 0, null, lessonId = "legacy-42")
    val replacement = viewed.copy(seconds = 91)
    val session = LearningRecord.selection(ctx).session
    viewed.save(prefs)
    val version = viewed.displayVersion(session)
    val selected = LearningRecord.withDisplayedReport(ctx, session, viewed.lessonId, version) { _, lesson -> lesson }
    assertEquals(viewed, selected)
    replacement.save(prefs)
    val rejected = runCatching {
      LearningRecord.withDisplayedReport(ctx, session, viewed.lessonId, version) { _, lesson ->
        LessonReport.delete(prefs, lesson.lessonId)
      }
    }
    assertTrue(rejected.exceptionOrNull() is IllegalStateException)
    assertEquals(replacement, LessonReport.read(prefs))
    assertNotEquals(version, replacement.displayVersion(session))
    assertNotEquals(version, viewed.displayVersion("another session"))
  }
}
