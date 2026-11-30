package ai.edulens.glasses

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Assume.assumeNotNull
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class LearningRecordTest {
  /** Run in two installations with an app-data reset between them, using disposable learner keys. */
  @Test fun restoreConfirmedHomePractice() = runBlocking {
    val args = InstrumentationRegistry.getArguments()
    val key = args.getString("recordKey")
    val sibling = args.getString("siblingKey")
    val mode = args.getString("recordMode")
    assumeNotNull(key, sibling, mode)
    val ctx = InstrumentationRegistry.getInstrumentation().targetContext
    assertNull(LearningRecord.selected(ctx))
    LearningRecord.open(ctx, key!!)
    val local = requireNotNull(LearningRecord.selected(ctx))
    val stamp = requireNotNull(args.getString("recordStamp")).toLong()
    if (mode == "save") {
      assertTrue(LearningRecord.reports(local).isEmpty())
      LearningRecord.setProfile(ctx, "High school", "Review later", "Slower speech")
      val report = LessonReport(stamp, 65, 6, 5, 1, "equivalent_fractions", true, FractionCheck(0, "matched", true))
      LearningRecord.save(local, report)
      assertTrue(LearningRecord.pending(local, stamp))
      LearningRecord.refresh(ctx)
      assertFalse(LearningRecord.pending(local, stamp))
      LearningRecord.save(local, report.copy(started = stamp + 1))
      assertTrue(LearningRecord.pending(local, stamp + 1))
    } else {
      val entries = LearningRecord.reports(local)
      assertEquals(listOf(stamp), entries.map { it.started })
      assertEquals("matched", entries.single().check?.result)
      assertEquals("Slower speech", LearningRecord.profile(local)?.getString("support"))
      LearningRecord.open(ctx, sibling!!)
      assertTrue(LearningRecord.reports(requireNotNull(LearningRecord.selected(ctx))).isEmpty())
      LearningRecord.open(ctx, key)
      LearningRecord.flag(local, stamp)
      LearningRecord.refresh(ctx)
      assertTrue(LearningRecord.flagged(local, stamp))
      LearningRecord.delete(local, stamp)
      LearningRecord.refresh(ctx)
      LearningRecord.close(ctx)
      LearningRecord.open(ctx, key)
      assertTrue(LearningRecord.reports(local).isEmpty())
    }
    LearningRecord.close(ctx)
  }
}
