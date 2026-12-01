package ai.edulens.glasses

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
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
      LearningRecord.setProfile(ctx, "High school", "Review later", "Slower speech", 0)
      // A form opened before that save still holds revision zero, even after a refresh.
      LearningRecord.refresh(ctx)
      val conflict = runCatching { LearningRecord.setProfile(ctx, "Middle school", "Review later", "Spoken only", 0) }
      assertTrue(conflict.exceptionOrNull()?.message?.contains("another device") == true)
      assertEquals("Slower speech", LearningRecord.profile(local)?.getString("support"))
      assertEquals(1, LearningRecord.profile(local)?.getInt("revision"))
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

  @Test fun fullSnapshotReconcilesConfirmedHistoryAndKeepsOfflineChanges() {
    val ctx = InstrumentationRegistry.getInstrumentation().targetContext
    val prefs = ctx.getSharedPreferences("restore-test", 0)
    prefs.edit().clear().commit()
    val report = LessonReport(1, 65, 6, 5, 1, "equivalent_fractions", true, FractionCheck(0, "matched", true))
    val original = JSONObject().put("entries", JSONArray((1L..5L).map { report.copy(started = it).json() }))
      .put("flagged", JSONArray(listOf(1, 2))).put("removed", JSONArray()).put("cursor", 2)
      .put("syncToken", "old").put("fullSnapshot", true)
    LearningRecord.applySync(prefs, original, emptyMap<String, String>(), true)
    LearningRecord.save(prefs, report.copy(started = 6))
    LearningRecord.flag(prefs, 3)
    LearningRecord.delete(prefs, 4)
    LearningRecord.save(prefs, report.copy(started = 7))
    val restored = JSONObject().put("entries", JSONArray(listOf(1L, 4L, 7L, 8L).map { report.copy(started = it).json() }))
      .put("flagged", JSONArray(listOf(8))).put("removed", JSONArray(listOf(5))).put("cursor", 2)
      .put("syncToken", "restored").put("fullSnapshot", true)
    // Flag and delete arrived on the phone while a save request was in flight.
    LearningRecord.applySync(prefs, restored, mapOf("pending:3" to "save", "pending:7" to "save"), false)
    assertEquals(listOf(8L, 7L, 6L, 3L, 1L), LearningRecord.index(prefs).dates)
    assertFalse(LearningRecord.flagged(prefs, 1))
    assertFalse(LearningRecord.flagged(prefs, 2))
    assertTrue(LearningRecord.flagged(prefs, 3))
    assertTrue(LearningRecord.flagged(prefs, 8))
    assertEquals(3, LearningRecord.pending(prefs))
    assertEquals("remove", prefs.getString("pending:4", null))
    assertEquals("restored", prefs.getString("syncToken", null))
  }
}
