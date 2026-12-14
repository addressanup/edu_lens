package ai.edulens.glasses

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import java.util.Locale

/** All calls run on the main thread. Each recognition session has its own listener. */
internal class PhoneSpeech(
  private val device: Device,
  private val message: (Int) -> Unit,
  private val setListening: (Boolean) -> Unit,
  private val submit: (String) -> Unit
) {
  interface Device {
    fun available(): Boolean
    fun granted(): Boolean
    fun requestPermission()
    fun start(listener: RecognitionListener): () -> Unit
  }

  private var pending = false
  private var foreground = true
  private var resumeGrantedRequest = false
  private var current: RecognitionListener? = null
  private var release: (() -> Unit)? = null

  fun playWhenIdle(play: () -> Unit) {
    // An earlier reply can finish after the learner has begun a new question.
    if (foreground && !pending && current == null) play()
  }

  fun request() {
    if (!foreground || pending || current != null) return
    if (!device.available()) return message(R.string.edulens_phone_speech_unavailable)
    if (device.granted()) start() else {
      pending = true
      device.requestPermission()
    }
  }

  fun permissionResult(granted: Boolean) {
    if (!pending) return
    pending = false
    if (!granted) message(R.string.edulens_phone_microphone_denied)
    else if (foreground) start()
    else resumeGrantedRequest = true
  }

  fun setForeground(visible: Boolean) {
    foreground = visible
    if (!visible && current != null) cancel()
    if (visible && resumeGrantedRequest) {
      resumeGrantedRequest = false
      if (device.granted()) start() else message(R.string.edulens_phone_microphone_denied)
    }
  }

  fun cancel() {
    // Invalidate before destroy. Android can still deliver queued callbacks afterward.
    pending = false
    resumeGrantedRequest = false
    if (current == null) return
    current = null
    val cleanup = release
    release = null
    cleanup?.invoke()
    setListening(false)
  }

  private fun start() {
    if (!device.available()) return message(R.string.edulens_phone_speech_unavailable)
    val listener = object : RecognitionListener {
      override fun onResults(results: Bundle) {
        if (current !== this) return
        val words = results.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()
        cancel()
        if (words.isNullOrBlank()) message(R.string.edulens_phone_speech_error) else submit(words)
      }
      override fun onError(code: Int) {
        if (current !== this) return
        cancel()
        message(R.string.edulens_phone_speech_error)
      }
      override fun onReadyForSpeech(params: Bundle?) {
        if (current === this) message(R.string.edulens_phone_listening)
      }
      override fun onBeginningOfSpeech() {}
      override fun onEndOfSpeech() {}
      override fun onRmsChanged(rms: Float) {}
      override fun onBufferReceived(buffer: ByteArray?) {}
      override fun onPartialResults(results: Bundle?) {}
      override fun onEvent(eventType: Int, params: Bundle?) {}
    }
    current = listener
    setListening(true)
    try {
      val cleanup = device.start(listener)
      if (current === listener) release = cleanup else cleanup()
    } catch (_: RuntimeException) {
      // The service can disappear between the availability check and the bind.
      if (current === listener) listener.onError(SpeechRecognizer.ERROR_CLIENT)
    }
  }
}

internal class AndroidPhoneSpeech(private val activity: Activity) : PhoneSpeech.Device {
  override fun available() = Build.VERSION.SDK_INT >= 31 && SpeechRecognizer.isOnDeviceRecognitionAvailable(activity)
  override fun granted() = activity.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
  override fun requestPermission() = activity.requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQUEST)

  override fun start(listener: RecognitionListener): () -> Unit {
    if (Build.VERSION.SDK_INT < 31) error("On-device speech requires Android 12")
    val speech = SpeechRecognizer.createOnDeviceSpeechRecognizer(activity)
    try {
      speech.setRecognitionListener(listener)
      speech.startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
        .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
        .putExtra(RecognizerIntent.EXTRA_LANGUAGE, Locale.US.toLanguageTag()))
    } catch (e: RuntimeException) {
      speech.destroy()
      throw e
    }
    return { speech.destroy() }
  }

  companion object { const val REQUEST = 1 }
}
