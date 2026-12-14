package ai.edulens.glasses

import android.graphics.Rect
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class HistoryObservationTest {
  private var time = 0L
  private val observer = HistoryObservation({ time }) { time += 40 }
  private val button = Rect(10, 50, 100, 100)
  private val target = HistoryTouch(1, button)
  private val newest = HistoryRow(1000, 1000, 1, button)

  @Test fun tapsOnlyOnceAtTheSettledLocation() {
    val tapped = mutableListOf<HistoryTouch>()
    val settled = HistoryTouch(1, Rect(10, 90, 100, 140))
    val started = observer.tapWhenSteady(find = {
      if (time < 120) target else settled
    }, tap = { tapped.add(it); time })
    assertEquals(280L, started)
    assertEquals(listOf(settled), tapped)
  }

  @Test fun unavailableControlAndReplacementWindowRestartTheWait() {
    val replacement = target.copy(windowId = 2)
    val started = observer.tapWhenSteady(find = {
      when {
        time == 120L -> null
        time < 280 -> target
        else -> replacement
      }
    }, tap = { assertEquals(replacement, it); time })
    assertEquals(440L, started)
  }

  @Test fun requiresRoomToTouchInsideTheScrollArea() {
    val viewport = Rect(0, 20, 150, 180)
    assertEquals(target, historyTouch(1, button, viewport, 48))
    for (clipped in listOf(Rect(10, 0, 100, 70), Rect(10, 20, 100, 85),
                           Rect(10, 95, 100, 180), Rect(10, 50, 100, 65),
                           Rect(10, 50, 20, 100), Rect(10, 50, 160, 100))) {
      assertNull(historyTouch(1, clipped, viewport, 48))
    }
  }

  @Test fun timesOutWithoutTouchingWhenTheControlNeverSettles() {
    val steady = observer.tapWhenSteady(find = {
      when ((time / 40) % 3) {
        0L -> null
        1L -> target
        else -> target.copy(windowId = 2)
      }
    }, tap = { error("A moving target received a tap") })
    assertNull(steady)
    assertEquals(15_000L, time)
    assertNull(observer.until { time += 15_001; target })
  }

  @Test fun acceptsTheNewestRowOnlyInsideTheOpenedHistory() {
    val opening = HistoryOpening(1000)
    assertFalse(opening.newestReady(inHistory = false, loadFailed = false, newest = newest))
    assertEquals("history-not-opened", opening.failure)
    assertFalse(opening.newestReady(inHistory = true, loadFailed = false, newest = null))
    assertEquals("history-no-rows", opening.failure)
    assertTrue(opening.newestReady(inHistory = true, loadFailed = false, newest = newest))
  }

  @Test fun preservesWrongNewestAndExplicitLoadFailure() {
    val opening = HistoryOpening(1000)
    assertFalse(opening.newestReady(inHistory = true, loadFailed = false, newest = newest.copy(number = 999)))
    assertFalse(opening.newestReady(inHistory = false, loadFailed = false, newest = null))
    assertFalse(opening.newestReady(inHistory = true, loadFailed = false, newest = null))
    assertEquals("history-wrong-newest", opening.failure)
    assertFalse(opening.newestReady(inHistory = true, loadFailed = true, newest = newest))
    assertEquals("history-load-failed", opening.failure)
  }

  @Test fun readsOnlyTheDurationOfTheNumberedReport() {
    for (seconds in listOf(1, 42, 59, 60, 100, 999, 1000, 2500)) {
      val minutes = if (seconds >= 60) "${seconds / 60}m " else ""
      val source = if (seconds % 2 == 0) "Phone stand" else "Glasses"
      val title = "Lesson $seconds · 12/12/2026, 2:16:40 PM · $source · $minutes${seconds % 60}s"
      val row = HistoryRow(seconds, seconds, 5, button)
      assertEquals(row, historyRow(title, 5, button))
      assertEquals(row, historyRow("$title · Selected", 5, button))
    }
    assertNull(historyRow("Lesson history", 1, button))
    assertNull(historyRow("Lesson 4294967296 · example · Glasses · 1s", 1, button))
  }

  @Test fun rejectsTheWrongRecordAtTheCorrectPosition() {
    for (tail in listOf("16m 39s", "16m 40", "15m 100s", "16m 40s copied", "under 1s", "")) {
      val row = requireNotNull(historyRow("Lesson 1000 · date · Phone stand · $tail", 1, button))
      val opening = HistoryOpening(1000)
      assertFalse(row.matchesRecord)
      assertFalse(opening.newestReady(true, false, row))
      assertEquals("history-wrong-newest", opening.failure)
    }
  }

  @Test fun sameNumberStillMovingDoesNotCountAsASettledSwipe() {
    val settled = newest.copy(bounds = Rect(0, 80, 200, 130))
    val ready = observer.steady {
      if (time < 240) newest.copy(bounds = Rect(0, time.toInt(), 200, 300)) else settled
    }
    assertEquals(settled, ready)
    assertEquals(400L, time)
  }
}
