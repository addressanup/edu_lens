package ai.edulens.glasses

import android.os.SystemClock
import com.meta.wearable.dat.core.types.DatResult
import com.meta.wearable.dat.display.types.DisplayError
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.yield

// DAT 1.1.0 maps an unacknowledged send to RENDERING_FAILED after five seconds.
// It gives the same error for invalid content. Never retry a fast rejection.
private const val DISPLAY_RESPONSE_MS = 5_000L

/** A static page replaces itself. Replaying the first animation frame would rewind the explanation. */
internal suspend fun sendFinalCue(
  isCurrent: () -> Boolean,
  nowMs: () -> Long = SystemClock::elapsedRealtime,
  send: suspend () -> DatResult<Boolean, DisplayError>,
): Boolean {
  repeat(2) { attempt ->
    if (attempt > 0) yield() // Let queued speech, hide and pause commands invalidate the cue.
    currentCoroutineContext().ensureActive()
    if (!isCurrent()) return false
    val started = nowMs()
    val result = send()
    // The SDK can return an error value even when its caller has been cancelled.
    currentCoroutineContext().ensureActive()
    if (!isCurrent()) return false
    if (result.getOrNull() == true) return true
    if (result.errorOrNull() != DisplayError.RENDERING_FAILED || nowMs() - started < DISPLAY_RESPONSE_MS) return false
  }
  return false
}
