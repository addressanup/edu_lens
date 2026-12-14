package ai.edulens.glasses

import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.SpeechRecognizer
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class PhoneSpeechTest {
  private var available = true
  private var granted = false
  private var bindFailure = false
  private var prompts = 0
  private var closed = 0
  private val listeners = mutableListOf<RecognitionListener>()
  private val messages = mutableListOf<Int>()
  private val questions = mutableListOf<String>()
  private val listening = mutableListOf<Boolean>()
  private val input = PhoneSpeech(object : PhoneSpeech.Device {
    override fun available() = available
    override fun granted() = granted
    override fun requestPermission() { prompts++ }
    override fun start(listener: RecognitionListener): () -> Unit {
      if (bindFailure) error("Service disconnected")
      listeners.add(listener)
      return { closed++ }
    }
  }, { messages.add(it) }, { listening.add(it) }, { questions.add(it) })

  private fun result(words: String) = Bundle().apply {
    putStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION, arrayListOf(words))
  }

  @Test fun unavailableDeviceNeverRequestsAudioPermission() {
    available = false
    input.request()
    assertEquals(0, prompts)
    assertTrue(listeners.isEmpty())
    assertEquals(R.string.edulens_phone_speech_unavailable, messages.single())
  }

  @Test fun aShownReplyRemainsShownWhenSpeechIsInterruptedOrReplaced() {
    val delivery = ReplyDelivery()
    delivery.begin(1)
    assertTrue(delivery.complete(1, shown = true))
    delivery.playbackStarted(1)
    delivery.playbackStopped()
    assertFalse(delivery.playbackFinished(1))
    delivery.begin(2)
    assertFalse(delivery.complete(1, shown = true))
    assertTrue(delivery.complete(2, shown = true))
    delivery.playbackStarted(2)
    assertFalse(delivery.playbackFinished(1))
    assertTrue(delivery.playbackFinished(2))
    assertFalse(delivery.complete(2, shown = true))
    delivery.playbackStarted(2)
    assertFalse(delivery.playbackFinished(2))
    assertEquals(2, delivery.displayed)
    assertEquals(1, delivery.heard)
  }

  @Test fun noticeOrCloseDiscardsLatePacketsAndPlaybackUntilAnotherQuestion() {
    val delivery = ReplyDelivery()
    assertFalse(delivery.receiving(0))
    delivery.begin(1)
    delivery.playbackStarted(1)
    assertFalse(delivery.playbackFinished(1))
    delivery.cancel()
    assertFalse(delivery.receiving(1))
    assertFalse(delivery.complete(1, shown = true))
    assertFalse(delivery.playbackFinished(1))
    delivery.begin(2)
    assertFalse(delivery.receiving(1))
    assertFalse(delivery.receiving(3))
    assertTrue(delivery.complete(2, shown = true))
    delivery.playbackStarted(2)
    delivery.cancel()
    assertFalse(delivery.playbackFinished(2))
    assertEquals(1, delivery.displayed)
    assertEquals(0, delivery.heard)
  }

  @Test fun denialAndRetryStartOnlyOnce() {
    input.request()
    input.request()
    assertEquals(1, prompts)
    input.permissionResult(false)
    assertEquals(R.string.edulens_phone_microphone_denied, messages.single())
    assertTrue(listeners.isEmpty())
    input.request()
    assertEquals(2, prompts)
    granted = true
    input.permissionResult(true)
    input.permissionResult(true)
    input.request()
    listeners.single().onResults(result("my turn"))
    listeners.single().onResults(result("duplicate"))
    assertEquals(listOf("my turn"), questions)
    assertEquals(listOf(true, false), listening)
    assertEquals(1, closed)
  }

  @Test fun lateTutorResponseIsSilentWhileWaitingForOrUsingTheMicrophone() {
    val played = mutableListOf<Int>()
    input.request()
    input.playWhenIdle { played.add(1) }
    granted = true
    input.permissionResult(true)
    input.playWhenIdle { played.add(2) }
    listeners.single().onResults(result("next"))
    input.playWhenIdle { played.add(3) }
    assertEquals(listOf(3), played)
    assertEquals(listOf("next"), questions)
  }

  @Test fun typedTurnInvalidatesOldCallbacksEvenDuringAnotherRecording() {
    granted = true
    input.request()
    val old = listeners.single()
    input.cancel()
    input.request()
    old.onError(7)
    old.onReadyForSpeech(null)
    old.onResults(result("stale"))
    assertTrue(messages.isEmpty())
    listeners.last().onResults(result("next"))
    assertEquals(listOf("next"), questions)
    assertEquals(2, closed)
  }

  @Test fun closingDuringPermissionOrRecognitionDropsLateCallbacks() {
    input.request()
    input.cancel()
    input.permissionResult(true)
    assertTrue(listeners.isEmpty())
    granted = true
    input.request()
    input.cancel()
    input.cancel()
    listeners.single().onResults(result("late"))
    assertTrue(questions.isEmpty())
    assertEquals(1, closed)
  }

  @Test fun aPermissionGrantDuringPauseStartsOnceOnResumeAndIsDiscardedOnClose() {
    input.request()
    input.setForeground(false)
    granted = true
    input.permissionResult(true)
    input.request()
    assertTrue(listeners.isEmpty())
    input.setForeground(true)
    input.setForeground(true)
    assertEquals(1, listeners.size)
    input.cancel()
    granted = false
    input.request()
    input.setForeground(false)
    granted = true
    input.permissionResult(true)
    input.cancel()
    input.setForeground(true)
    assertEquals(1, listeners.size)
  }

  @Test fun pausingStopsRecordingAndDropsLateResultsWithoutRestartingOnResume() {
    granted = true
    input.request()
    input.setForeground(false)
    assertEquals(1, closed)
    listeners.single().onResults(result("background question"))
    input.playWhenIdle { fail("Tutor audio played in the background") }
    input.request()
    input.setForeground(true)
    assertTrue(questions.isEmpty())
    assertEquals(1, listeners.size)
    input.request()
    listeners.last().onResults(result("new question"))
    assertEquals(listOf("new question"), questions)
  }

  @Test fun missingRecognizerAndEmptyTranscriptRecoverForAnotherTry() {
    granted = true
    bindFailure = true
    input.request()
    bindFailure = false
    input.request()
    listeners.single().onResults(Bundle())
    assertEquals(listOf(true, false, true, false), listening)
    assertEquals(List(2) { R.string.edulens_phone_speech_error }, messages)
    assertTrue(questions.isEmpty())
  }
}
