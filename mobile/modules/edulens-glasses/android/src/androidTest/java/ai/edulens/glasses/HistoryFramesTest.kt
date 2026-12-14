package ai.edulens.glasses

import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class HistoryFramesTest {
  private val header = "** Graphics info for pid 5541 [ai.edulens.student] **"
  private fun sample(total: Long, janky: Long) = """
    Applications Graphics Acceleration Info:
    $header
    Stats since: 354181092500ns
    Total frames rendered: $total
    Janky frames: $janky (12.17%)
    Janky frames (legacy): 7 (3.70%)
  """.trimIndent()

  @Test fun countsOnlyNewFramesIncludingASmoothInterval() {
    assertEquals(HistoryFrames(60, 6), historyFrames(sample(140, 23), sample(200, 29)))
    assertEquals(HistoryFrames(60, 0), historyFrames(sample(140, 23), sample(200, 23)))
    val empty = sample(0, 0).replace("0 (12.17%)", "0 (-nan%)")
    assertEquals(HistoryFrames(4, 1), historyFrames(empty, sample(4, 1)))
  }

  @Test fun rejectsAChangedProcessOrEpoch() {
    val before = sample(100, 5)
    val after = sample(200, 10)
    for (changed in listOf(after.replace("5541", "5542"), after.replace("ai.edulens.student", "ai.edulens.student.phone"),
                           after.replace("354181092500ns", "354181092501ns"))) {
      assertNull(historyFrames(before, changed))
    }
    for (invalid in listOf("0ns", "-1ns", "1ms", "9223372036854775808ns")) {
      assertNull(historyFrames(before.replace("354181092500ns", invalid), after.replace("354181092500ns", invalid)))
    }
  }

  @Test fun rejectsAmbiguousOrMissingCounterBlocks() {
    val before = sample(80, 4)
    val after = sample(120, 6)
    for (invalid in listOf(after + "\n" + header, after + "\n" + header.replace("student", "other"),
                           after + "\nStats since: 354181092500ns", after + "\nTotal frames rendered: 120",
                           after + "\nJanky frames: 6", after.replace("Janky frames: ", "Legacy frames: "),
                           after.replace(header, "") + "\n" + header, after.replace("rendered: 120", "rendered: 120x"))) {
      assertNull(historyFrames(before, invalid))
    }
  }

  @Test fun rejectsImpossibleAbsoluteCountersAndDeltas() {
    val before = sample(140, 23)
    for (after in listOf(sample(139, 23), sample(140, 23), sample(200, 22), sample(141, 25),
                         sample(200, 201), sample(200, -1), sample(Int.MAX_VALUE.toLong() + 141, 23))) {
      assertNull(historyFrames(before, after))
    }
    assertNull(historyFrames(sample(140, 141), sample(200, 145)))
  }
}
