package ai.edulens.glasses

import android.graphics.Rect
import android.os.Build
import android.os.Bundle
import android.os.ParcelFileDescriptor
import android.os.SystemClock
import android.view.InputDevice
import android.view.MotionEvent
import android.view.accessibility.AccessibilityNodeInfo
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assume.assumeNotNull
import org.junit.Test
import org.junit.runner.RunWith

/** Drives a separately installed release APK. The host prepares the disposable record and key. */
@RunWith(AndroidJUnit4::class)
class PackagedHistoryPerformanceTest {
  private val instrumentation = InstrumentationRegistry.getInstrumentation()
  private val automation by lazy { instrumentation.uiAutomation }
  private val app = "ai.edulens.student"
  private fun now() = SystemClock.elapsedRealtime()
  private val observer = HistoryObservation(::now) { SystemClock.sleep(40) }
  private val minimumButtonSide by lazy {
    (48 * instrumentation.targetContext.resources.displayMetrics.density).toInt()
  }

  private fun failTrial(reason: String): Nothing {
    instrumentation.sendStatus(2, Bundle().apply { putString("historyFailure", reason) })
    error("Packaged history measurement failed ($reason).")
  }

  private fun shell(command: String) = ParcelFileDescriptor.AutoCloseInputStream(
    automation.executeShellCommand(command)
  ).bufferedReader().use { it.readText() }

  private fun visible(): List<AccessibilityNodeInfo> {
    if (Build.VERSION.SDK_INT >= 33) automation.clearCache()
    val root = automation.rootInActiveWindow ?: return emptyList()
    if (Build.VERSION.SDK_INT < 33 && !root.refresh()) return emptyList()
    if (root.packageName?.toString() != app) return emptyList()
    val values = mutableListOf<AccessibilityNodeInfo>()
    fun visit(node: AccessibilityNodeInfo) {
      if (node.isVisibleToUser) values.add(node)
      for (i in 0 until node.childCount) node.getChild(i)?.let(::visit)
    }
    visit(root)
    return values
  }

  private val AccessibilityNodeInfo.label: String
    get() = contentDescription?.toString()?.takeIf { it.isNotBlank() } ?: text?.toString().orEmpty()

  private fun AccessibilityNodeInfo.bounds() = Rect().also(::getBoundsInScreen)

  private fun scrollArea(nodes: List<AccessibilityNodeInfo>): Rect? {
    val root = nodes.firstOrNull()?.bounds() ?: return null
    val area = nodes.firstOrNull { it.isScrollable }?.bounds() ?: return null
    return area.takeIf { it.intersect(root) && it.height() >= 5 }
  }

  private fun send(down: Long, action: Int, x: Float, y: Float, rejection: String) {
    val event = MotionEvent.obtain(down, SystemClock.uptimeMillis(), action, x, y, 0)
    event.source = InputDevice.SOURCE_TOUCHSCREEN
    try {
      // Wait for the gesture endpoints. Waiting for the app on every move stalls the drag itself.
      if (!automation.injectInputEvent(event, action != MotionEvent.ACTION_MOVE)) failTrial(rejection)
    } finally { event.recycle() }
  }

  private fun touch(target: HistoryTouch): Long {
    val rect = target.bounds
    val down = SystemClock.uptimeMillis()
    val start = now()
    send(down, MotionEvent.ACTION_DOWN, rect.exactCenterX(), rect.exactCenterY(), "touch-rejected")
    send(down, MotionEvent.ACTION_UP, rect.exactCenterX(), rect.exactCenterY(), "touch-rejected")
    return start
  }

  private fun open(label: String, unavailable: String, restoring: Boolean = false): Long {
    var scrolls = 0
    var nextScroll = now() + 250
    return observer.tapWhenSteady(find = {
      val nodes = visible()
      if (restoring && nodes.any { it.label == "Last lesson" }) failTrial("unexpected-existing-report")
      val scroll = scrollArea(nodes)
      val viewport = scroll ?: nodes.firstOrNull()?.bounds()
      val control = nodes.firstOrNull { it.label == label && it.refresh() && it.isVisibleToUser && it.label == label }
      val bounds = control?.bounds()
      val enabled = control?.let { it.isEnabled && it.isClickable } == true
      val target = if (control != null && enabled && bounds != null && viewport != null) {
        historyTouch(control.windowId, bounds, viewport, minimumButtonSide)
      } else null
      if (target == null && scroll != null && (control == null || enabled) && scrolls < 4 && now() >= nextScroll) {
        swipe(scroll, towardStart = bounds != null && bounds.centerY() < scroll.centerY())
        scrolls++
        nextScroll = now() + 250
      }
      target
    }, tap = ::touch) ?: failTrial(unavailable)
  }

  private fun first(nodes: List<AccessibilityNodeInfo>, area: Rect) = nodes.asSequence()
    .filter { it.label.startsWith("Lesson ") }
    .mapNotNull { historyRow(it.label, it.windowId, it.bounds()) }
    .filter { Rect.intersects(area, it.bounds) }
    .minByOrNull { it.bounds.top }

  private fun swipe(rect: Rect, towardStart: Boolean = false) {
    val x = rect.exactCenterX()
    val edge = rect.height() / 5
    val top = (rect.top + edge).toFloat()
    val bottom = (rect.bottom - edge).toFloat()
    val (from, to) = if (towardStart) top to bottom else bottom to top
    val down = SystemClock.uptimeMillis()
    send(down, MotionEvent.ACTION_DOWN, x, from, "swipe-rejected")
    while (true) {
      SystemClock.sleep(8)
      val elapsed = SystemClock.uptimeMillis() - down
      if (elapsed >= 350) break
      send(down, MotionEvent.ACTION_MOVE, x, from + (to - from) * (elapsed / 350f), "swipe-rejected")
    }
    send(down, MotionEvent.ACTION_UP, x, to, "swipe-rejected")
  }

  private fun inHistory(nodes: List<AccessibilityNodeInfo>) = nodes.any { it.label == "Close lesson history" }
  private fun loadFailed(nodes: List<AccessibilityNodeInfo>) = nodes.any { it.label == "Retry history" }

  // Recheck the actual row and its position so a prior fling cannot count as another swipe.
  private fun settledList(newest: Int, previous: HistoryRow? = null): Pair<HistoryRow, Rect> =
    observer.steady {
      val screen = visible()
      if (loadFailed(screen)) failTrial("history-load-failed")
      if (!inHistory(screen)) return@steady null
      val area = scrollArea(screen) ?: return@steady null
      val row = first(screen, area) ?: return@steady null
      if (previous == null && row.number != newest) return@steady null
      if (previous != null && (row.windowId != previous.windowId || row.number >= previous.number)) return@steady null
      row to area
    }?.also { if (!it.first.matchesRecord) failTrial("history-wrong-row") } ?: failTrial("history-swipe-stalled")

  @Test fun restoreAndScroll() {
    val size = InstrumentationRegistry.getArguments().getString("packagedHistorySize")
    assumeNotNull(size)
    val count = requireNotNull(size).toInt()
    require(count in setOf(100, 1000, 2500))
    val start = open("Open and restore record", "restore-control", restoring = true)
    observer.until(start) {
      val screen = visible()
      true.takeIf { screen.any { it.label.startsWith("Home practice · Saved to learner record") } &&
        screen.any { it.label.startsWith("Latest topic · ") } }
    } ?: failTrial("report-unconfirmed")
    val reportMs = now() - start
    val opened = open("Browse lesson history", "browse-control")
    val opening = HistoryOpening(count)
    observer.until(opened) {
      val screen = visible()
      val ready = opening.newestReady(inHistory(screen), loadFailed(screen), scrollArea(screen)?.let { first(screen, it) })
      if (opening.failure == "history-load-failed") failTrial(opening.failure)
      true.takeIf { ready }
    } ?: failTrial(opening.failure)
    val historyMs = now() - opened
    var list = settledList(count)
    val positions = JSONArray().put(list.first.number)
    val durations = JSONArray().put(list.first.seconds)
    val before = shell("dumpsys gfxinfo $app")
    repeat(3) {
      swipe(list.second)
      // Keep accessibility tree reads out of the initial fling, then require a stable row.
      SystemClock.sleep(650)
      list = settledList(count, list.first)
      positions.put(list.first.number)
      durations.put(list.first.seconds)
    }
    val rendered = historyFrames(before, shell("dumpsys gfxinfo $app")) ?: failTrial("frame-counters")
    val metrics = JSONObject().put("firstReportMs", reportMs).put("historyMs", historyMs)
      .put("firstVisibleLessons", positions).put("firstVisibleSeconds", durations)
      .put("frames", rendered.frames).put("jankyFrames", rendered.jankyFrames)
    File(instrumentation.targetContext.filesDir, "history-ui.json").writeText(metrics.toString())
  }
}
