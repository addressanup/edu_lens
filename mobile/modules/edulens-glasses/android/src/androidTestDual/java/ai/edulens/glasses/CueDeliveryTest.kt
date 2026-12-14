package ai.edulens.glasses

import androidx.test.ext.junit.runners.AndroidJUnit4
import com.meta.wearable.dat.core.types.DatResult
import com.meta.wearable.dat.display.types.DisplayError
import kotlinx.coroutines.cancel
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class CueDeliveryTest {
  private val accepted = DatResult.success<Boolean, DisplayError>(true)
  private val rejected = DatResult.failure<Boolean, DisplayError>(DisplayError.RENDERING_FAILED)

  @Test fun aSlowSuccessDoesNotSendAgain() = runBlocking {
    var calls = 0
    assertTrue(sendFinalCue({ true }, { calls * 5_100L }) { calls++; accepted })
    assertEquals(1, calls)
  }

  @Test fun finalPageCanFinishAfterTheSpokenReply() = runBlocking {
    val reply = ReplyDelivery().apply { begin(7); playbackStarted(7) }
    var time = 0L
    var calls = 0
    val sent = sendFinalCue({ true }, { time }) {
      if (++calls == 1) {
        assertTrue(reply.complete(7))
        assertTrue(reply.playbackFinished(7))
        time += 5_000L
        rejected
      } else accepted
    }
    assertTrue(sent)
    assertEquals(2, calls)
    assertEquals(1, reply.heard)
  }

  @Test fun aSecondSlowFailureEndsTheAttempt() = runBlocking {
    var calls = 0
    assertFalse(sendFinalCue({ true }, { calls * 5_007L }) { calls++; rejected })
    assertEquals(2, calls)
  }

  @Test fun aFastRenderingFailureIsFinal() = runBlocking {
    var calls = 0
    assertFalse(sendFinalCue({ true }, { calls * 4_999L }) { calls++; rejected })
    assertEquals(1, calls)
  }

  @Test fun aFalseResultOrAnotherErrorIsFinalEvenAfterFiveSeconds() = runBlocking {
    val results = DisplayError.entries.filter { it != DisplayError.RENDERING_FAILED }
      .map { DatResult.failure<Boolean, DisplayError>(it) } + DatResult.success<Boolean, DisplayError>(false)
    for (result in results) {
      var calls = 0
      assertFalse(sendFinalCue({ true }, { calls * 6_000L }) { calls++; result })
      assertEquals(1, calls)
    }
  }

  @Test fun invalidatedCuesCannotStartOrFinish() = runBlocking {
    assertFalse(sendFinalCue({ false }) { error("A stale page was sent") })
    for (result in listOf(accepted, rejected)) {
      var current = true
      var calls = 0
      assertFalse(sendFinalCue({ current }, { calls * 5_100L }) {
        calls++
        current = false
        result
      })
      assertEquals(1, calls)
    }
  }

  @Test fun aQueuedHideCanPreventTheSecondSend() = runBlocking {
    var current = true
    var calls = 0
    assertFalse(sendFinalCue({ current }, { calls * 5_007L }) {
      calls++
      launch { current = false }
      rejected
    })
    assertEquals(1, calls)
  }

  @Test fun cancellationWinsEvenWhenTheSdkReturnsAValue() = runBlocking {
    for (result in listOf(accepted, rejected)) {
      var calls = 0
      val job = launch {
        sendFinalCue({ true }, { calls * 5_100L }) {
          calls++
          currentCoroutineContext().cancel()
          result
        }
        error("An acknowledgement was processed after cancellation")
      }
      job.join()
      assertTrue(job.isCancelled)
      assertEquals(1, calls)
    }
  }
}
