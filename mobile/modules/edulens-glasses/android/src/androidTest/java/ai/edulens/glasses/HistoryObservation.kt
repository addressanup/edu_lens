package ai.edulens.glasses

import android.graphics.Rect

internal data class HistoryTouch(val windowId: Int, val bounds: Rect)

// The list derives its number from position. Only the duration comes from the seeded record.
internal data class HistoryRow(val number: Int, val seconds: Int?, val windowId: Int, val bounds: Rect) {
  val matchesRecord get() = number == seconds
}

private val lessonNumber = Regex("""^Lesson ([1-9]\d*) · """)
private val duration = Regex(""" · (?:Phone stand|Glasses) · (?:([1-9]\d?)m )?([0-9]|[1-5][0-9])s(?: · Selected)?$""")

internal fun historyRow(label: String, windowId: Int, bounds: Rect): HistoryRow? {
  val number = lessonNumber.find(label)?.groupValues?.get(1)?.toIntOrNull() ?: return null
  val seconds = duration.find(label)?.let {
    (it.groupValues[1].toIntOrNull() ?: 0) * 60 + it.groupValues[2].toInt()
  }
  return HistoryRow(number, seconds, windowId, bounds)
}

/** Accessibility can report a clickable button even when only its edge is on screen. */
internal fun historyTouch(windowId: Int, bounds: Rect, viewport: Rect, minimumSide: Int): HistoryTouch? {
  if (bounds.width() < minimumSide || bounds.height() < minimumSide || !viewport.contains(bounds)) return null
  // These buttons sit inside a padded vertical ScrollView. An edge flush with its
  // viewport can be a clipped button whose full height Android did not report.
  if (bounds.top <= viewport.top || bounds.bottom >= viewport.bottom) return null
  return HistoryTouch(windowId, bounds)
}

internal class HistoryObservation(private val now: () -> Long, private val pause: () -> Unit) {
  fun <T : Any> until(start: Long = now(), probe: () -> T?): T? {
    while (now() - start < 15_000) {
      val result = probe()
      if (now() - start >= 15_000) break
      if (result != null) return result
      pause()
    }
    return null
  }

  fun tapWhenSteady(find: () -> HistoryTouch?, tap: (HistoryTouch) -> Long): Long? = steady(find)?.let(tap)

  fun <T : Any> steady(find: () -> T?): T? {
    var previous: T? = null
    var since = now()
    var samples = 0
    return until {
      val fresh = find()
      if (fresh == null || fresh != previous) {
        previous = fresh
        since = now()
        samples = 0
      }
      samples++
      fresh?.takeIf { samples >= 3 && now() - since >= 150 }
    }
  }
}

internal class HistoryOpening(private val expected: Int) {
  var failure = "history-not-opened"
    private set

  fun newestReady(inHistory: Boolean, loadFailed: Boolean, newest: HistoryRow?): Boolean {
    if (loadFailed) failure = "history-load-failed"
    if (!inHistory || failure == "history-load-failed") return false
    if (newest?.number == expected && newest.matchesRecord) return true
    if (newest != null) failure = "history-wrong-newest"
    else if (failure == "history-not-opened") failure = "history-no-rows"
    return false
  }
}
