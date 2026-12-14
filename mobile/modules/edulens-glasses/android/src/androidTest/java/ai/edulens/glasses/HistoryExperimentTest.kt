package ai.edulens.glasses

import android.content.Context
import android.content.SharedPreferences
import android.os.Debug
import android.os.SystemClock
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.util.UUID
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeNotNull
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/** The loopback fixture and two process launches are driven by scripts/android_history.py. */
@RunWith(AndroidJUnit4::class)
class HistoryExperimentTest {
  private val args = InstrumentationRegistry.getArguments()
  private val ctx = InstrumentationRegistry.getInstrumentation().targetContext
  private val key get() = requireNotNull(args.getString("syntheticKey"))
  private val count by lazy { requireNotNull(args.getString("historySize")).toInt().also { require(it in setOf(100, 1000, 2500)) } }

  @Before fun requireExperimentFixture() {
    assumeNotNull(args.getString("syntheticKey"), args.getString("historySize"))
  }

  private fun id(index: Int) = UUID(0, index.toLong()).toString()
  private fun lesson(index: Int) = LessonReport(1700000000000L + index, index.toLong() + 10, 2, 1, 0,
    "equivalent_fractions", check = FractionCheck(index % 15, "matched", reasoningStatus = "valid"),
    lessonId = id(index), displayed = 0, heard = 1)
  private fun now() = SystemClock.elapsedRealtimeNanos()
  private fun ms(start: Long) = (now() - start) / 1_000_000.0
  private fun evidence(report: JSONObject) {
    File(ctx.filesDir, "history-experiment.json").writeText(report.put("size", count).toString())
  }

  private fun JSONObject.recordTiming(prefix: String, timing: JournalTiming) {
    put(prefix + "IndexMs", timing.indexNanos / 1_000_000.0)
    put(prefix + "IndexRebuilds", timing.indexRebuilds)
    put(prefix + "ApplyMs", timing.responseApplyNanos / 1_000_000.0)
    put(prefix + "CommitMs", timing.commitNanos / 1_000_000.0)
  }

  private class MemorySampler {
    private val active = AtomicBoolean(true)
    val baselinePss = Debug.getPss()
    var peakPss = baselinePss
      private set
    var peakHeap = 0L
      private set
    var samples = 0
      private set
    private val sampler = thread(name = "history-memory-sample", isDaemon = true) {
      while (active.get()) { sample(); SystemClock.sleep(30) }
    }
    private fun sample() {
      peakPss = maxOf(peakPss, Debug.getPss())
      val heap = Runtime.getRuntime()
      peakHeap = maxOf(peakHeap, heap.totalMemory() - heap.freeMemory())
      samples++
    }
    fun finish() {
      active.set(false)
      sampler.join()
      sample()
      check(peakPss > 0 && peakHeap > 0)
    }
  }

  private fun checkHistory(prefs: SharedPreferences, extra: Int, removed: Set<Int> = emptySet(),
                           flagged: Set<Int> = emptySet()) {
    val expected = (1..count + extra).filterNot { it in removed }
    val history = LearningRecord.index(prefs).history
    assertEquals(expected.asReversed().map(::id), history.map { it.id })
    for (i in expected) {
      assertEquals(lesson(i), LearningRecord.report(prefs, id(i)))
      assertEquals((i <= count && i % 10 == 0) || i in flagged, LearningRecord.flagged(prefs, id(i)))
    }
    for (i in removed) {
      assertNull(LearningRecord.report(prefs, id(i)))
      assertFalse(LearningRecord.flagged(prefs, id(i)))
      assertFalse(LearningRecord.pending(prefs, id(i)))
    }
    assertTrue(LearningRecord.unresolved(prefs).isEmpty())
  }

  private fun checkProfile(prefs: SharedPreferences) {
    val profile = requireNotNull(LearningRecord.profile(prefs))
    assertEquals(1, profile.getInt("revision"))
    assertEquals("High school", profile.getString("stage"))
    assertEquals("Review later", profile.getString("goal"))
    assertEquals("Spoken only", profile.getString("support"))
    assertEquals("English", profile.getString("language"))
  }

  @Test fun coldRestoreAndQueueInterruptedWrite() = runBlocking {
    assertNull(LearningRecord.selected(ctx))
    val size = count
    val memory = MemorySampler()
    val cold = JournalTiming()
    val start = now()
    val metrics = JSONObject()
    val prefs: SharedPreferences
    try {
      LearningRecord.open(ctx, key, cold)
      metrics.put("coldRestoreMs", ms(start))
      prefs = requireNotNull(LearningRecord.selected(ctx))
      val latest = LearningRecord.index(prefs).history.first()
      assertEquals(lesson(size), LearningRecord.report(prefs, latest.id))
      metrics.put("firstNativeReportMs", ms(start))
    } finally {
      memory.finish()
    }
    metrics.put("baselinePssKiB", memory.baselinePss).put("peakSampledPssKiB", memory.peakPss)
      .put("peakSampledJavaHeapBytes", memory.peakHeap).put("memorySamples", memory.samples)
    metrics.recordTiming("cold", cold)
    checkHistory(prefs, 0)

    var tick = now()
    LearningRecord.refresh(ctx)
    metrics.put("unchangedSyncMs", ms(tick))
    val update = JournalTiming()
    tick = now()
    LearningRecord.save(prefs, lesson(size + 1), update)
    val queued = now()
    LearningRecord.refresh(ctx, update)
    val confirmed = now()
    metrics.put("oneReportSyncMs", (confirmed - tick) / 1_000_000.0)
    metrics.put("oneReportLocalSaveMs", (queued - tick) / 1_000_000.0)
    metrics.put("oneReportRefreshMs", (confirmed - queued) / 1_000_000.0)
    metrics.recordTiming("oneReport", update)
    assertEquals("A confirmed one-report update must keep the warm history index", 0, update.indexRebuilds)
    assertEquals(lesson(size + 1), LearningRecord.report(prefs, id(size + 1)))

    LearningRecord.flag(prefs, id(1))
    LearningRecord.save(prefs, lesson(size + 2))
    LearningRecord.delete(prefs, id(2))
    val lostReply = runCatching { LearningRecord.setProfile(ctx, "High school", "Review later", "Spoken only", 0) }
    assertTrue("The committed upload must lose its response", lostReply.isFailure)
    assertEquals(3, LearningRecord.pending(prefs))
    assertTrue(prefs.contains("pendingProfile"))
    check(ctx.getSharedPreferences("history-experiment", Context.MODE_PRIVATE).edit()
      .putString("previousSession", LearningRecord.selection(ctx).session).commit())
    evidence(metrics)
  }

  @Test fun restartAndRetryInterruptedRestore() = runBlocking {
    val size = count
    assertFalse("A fresh process must reconnect with its key", LearningRecord.signedIn())
    val prefs = requireNotNull(LearningRecord.selected(ctx))
    val previous = requireNotNull(ctx.getSharedPreferences("history-experiment", Context.MODE_PRIVATE)
      .getString("previousSession", null))
    assertNotEquals(previous, LearningRecord.selection(ctx).session)
    assertEquals(3, LearningRecord.pending(prefs))
    assertTrue(prefs.contains("pendingProfile"))
    val metrics = JSONObject()
    var tick = now()
    LearningRecord.open(ctx, key)
    metrics.put("retryAfterRestartMs", ms(tick))
    assertEquals(0, LearningRecord.pending(prefs))
    assertFalse(prefs.contains("pendingProfile"))
    checkProfile(prefs)
    checkHistory(prefs, 2, setOf(2), setOf(1))
    LearningRecord.close(ctx)
    LearningRecord.open(ctx, key)
    checkProfile(prefs)

    // Request a replacement snapshot while retaining the complete working journal and a new pending flag.
    check(prefs.edit().remove("cursor").remove("syncToken").commit())
    LearningRecord.flag(prefs, id(3))
    assertTrue("The full response must be interrupted", runCatching { LearningRecord.refresh(ctx) }.isFailure)
    assertEquals(1, LearningRecord.pending(prefs))
    assertFalse(prefs.contains("cursor"))
    checkHistory(prefs, 2, setOf(2), setOf(1, 3))
    tick = now()
    LearningRecord.refresh(ctx)
    metrics.put("retryFullRestoreMs", ms(tick))
    assertEquals(0, LearningRecord.pending(prefs))
    checkHistory(prefs, 2, setOf(2), setOf(1, 3))
    checkProfile(prefs)
    assertEquals(lesson(size + 2), LearningRecord.report(prefs, id(size + 2)))
    evidence(metrics)
  }
}
