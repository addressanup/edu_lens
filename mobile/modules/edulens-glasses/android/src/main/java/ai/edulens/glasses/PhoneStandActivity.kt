package ai.edulens.glasses

import android.app.Activity
import android.content.pm.PackageManager
import android.os.Bundle
import android.os.SystemClock
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.view.View
import android.view.inputmethod.EditorInfo
import androidx.core.view.WindowCompat
import android.view.WindowManager
import android.widget.*
import androidx.annotation.StringRes
import kotlinx.coroutines.*
import java.util.UUID

class PhoneStandActivity : Activity() {
  private val scope = MainScope()
  private val record by lazy { LearningRecord.selected(this) }
  private var wire: LessonLink? = null
  private var camera: PhoneStandCamera? = null
  private var voice: TextToSpeech? = null
  private var voiceReady = false
  private val speechDevice = AndroidPhoneSpeech(this)
  private val speech = PhoneSpeech(speechDevice, { status.setText(it) }, { listening ->
    if (listening) stopVoice()
    listen.isEnabled = !listening && active && !closing && speechDevice.available()
  }, ::ask)
  private lateinit var status: TextView
  private lateinit var query: EditText
  private lateinit var send: Button
  private lateinit var listen: Button
  private var turn = 0
  private val delivery = ReplyDelivery()
  private val lessonId = UUID.randomUUID().toString()
  private var active = false
  private var resumed = false
  private var started = 0L
  private var clock = 0L
  private var guided = false
  private val scores = LessonScores()
  private val response = mutableListOf<String>()
  private var closing = false

  override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(savedInstanceState)
    window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
    WindowCompat.setDecorFitsSystemWindows(window, false)
    val layout = PhoneStandLayout(this)
    val controls = layout.controls
    val preview = layout.preview
    status = TextView(this).apply {
      setText(R.string.edulens_phone_connecting)
      accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
    }
    query = EditText(this).apply {
      setHint(R.string.edulens_phone_question_hint)
      setSingleLine()
      importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO
      imeOptions = EditorInfo.IME_ACTION_SEND
      setOnEditorActionListener { _, action, _ ->
        if (action == EditorInfo.IME_ACTION_SEND) { ask(text.toString()); true } else false
      }
    }
    send = Button(this).apply { setText(R.string.edulens_phone_send); isEnabled = false; setOnClickListener { ask(query.text.toString()) } }
    listen = Button(this).apply {
      setText(R.string.edulens_phone_speak)
      isEnabled = false
      setOnClickListener { if (active && !closing) speech.request() }
    }
    listOf(status, query, send, listen).forEach(controls::addView)
    if (!speechDevice.available()) {
      controls.addView(TextView(this).apply { setText(R.string.edulens_phone_speech_unavailable) })
    }
    controls.addView(Button(this).apply { setText(R.string.edulens_phone_end); setOnClickListener { endLesson() } })
    setContentView(layout)
    val profile = record?.let { LearningRecord.profile(it) }
    voice = TextToSpeech(this) { result ->
      val engine = voice
      val local = engine?.voices?.firstOrNull { it.locale.language == "en" && !it.isNetworkConnectionRequired }
      voiceReady = result == TextToSpeech.SUCCESS && local != null && engine?.setVoice(local) == TextToSpeech.SUCCESS
      if (profile?.optString("support") == "Slower speech") engine?.setSpeechRate(0.75f)
    }
    voice?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
      override fun onStart(id: String?) {}
      override fun onError(id: String?) {}
      override fun onDone(id: String?) { runOnUiThread { id?.toIntOrNull()?.let(delivery::playbackFinished) } }
    })
    scope.launch {
      try {
        val history = withContext(Dispatchers.IO) { priorAttempts(this@PhoneStandActivity, record) }
        val link = LessonLink("ws://127.0.0.1:8000/api/v1/glasses/live", false, history,
          profile?.optString("stage"), profile?.optString("goal"), scores, "phone_stand")
        wire = link
        val ready = withTimeout(10000) { link.events.receive() }
        check(ready.optString("type") == "ready")
        val builtIn = ready.optString("tutorMode") == "built_in_only"
        val earlier = ready.opt("earlierPractice") == true
        val readyPrompt = when {
          builtIn && earlier -> R.string.edulens_phone_built_in_return
          builtIn -> R.string.edulens_phone_built_in_ready
          earlier -> R.string.edulens_phone_return
          else -> R.string.edulens_phone_ready
        }
        camera = PhoneStandCamera(preview, { bytes ->
          link.frame(bytes)
          if (!active) {
            started = System.currentTimeMillis()
            clock = SystemClock.elapsedRealtime()
            active = true
            send.isEnabled = true
            listen.isEnabled = speechDevice.available()
            status.setText(readyPrompt)
          }
        }, { stopWithMessage(R.string.edulens_phone_camera_stopped) })
        if (resumed) camera?.open()
        for (event in link.events) {
          val paused = event.optBoolean("paused")
          if (paused && camera != null) {
            stopVoice()
            speech.cancel()
            listen.isEnabled = false
            response.clear()
            camera?.close()
            camera = null
            preview.visibility = View.GONE
          }
          val id = event.opt("id") as? Int ?: continue
          val type = event.optString("type")
          if (!delivery.receiving(id) || (camera == null && !paused && type != "notice")) continue
          when (type) {
            "say" -> response.add(event.getString("text"))
            "notice" -> {
              delivery.cancel()
              response.clear()
              status.text = event.getString("text")
            }
            "done" -> {
              val words = response.joinToString(" ")
              response.clear()
              delivery.complete(id, shown = words.isNotBlank())
              if (words.isBlank()) continue
              status.text = words
              // Displaying the complete reply makes it available for a text-only follow-up.
              link.heard(id)
              speech.playWhenIdle {
                if (voiceReady && voice?.speak(words, TextToSpeech.QUEUE_FLUSH, null, id.toString()) == TextToSpeech.SUCCESS) {
                  delivery.playbackStarted(id)
                }
              }
              guided = guided || event.optBoolean("guided")
              scores.practice(id, event.opt("practice") as? String)
            }
          }
        }
        stopWithMessage(R.string.edulens_phone_disconnected)
      } catch (e: CancellationException) { if (e is TimeoutCancellationException) stopWithMessage(R.string.edulens_phone_connection_timeout) else throw e }
      catch (_: Exception) { stopWithMessage(R.string.edulens_phone_connection_error) }
    }
  }

  private fun stopVoice() {
    delivery.playbackStopped()
    voice?.stop()
  }

  private fun ask(input: String) {
    val words = input.trim().take(1000)
    if (closing || !active || words.isEmpty()) return
    if (Regex("""end\s+(?:the\s+)?lesson[.!?]*""", RegexOption.IGNORE_CASE).matches(words)) {
      endLesson()
      return
    }
    stopVoice()
    speech.cancel()
    query.text.clear()
    response.clear()
    status.setText(R.string.edulens_phone_waiting)
    turn++
    delivery.begin(turn)
    try { wire?.ask(turn, words) } catch (_: Exception) { stopWithMessage(R.string.edulens_phone_disconnected) }
  }

  override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
    super.onRequestPermissionsResult(requestCode, permissions, grantResults)
    if (requestCode == AndroidPhoneSpeech.REQUEST && !closing && active) {
      speech.permissionResult(grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED)
    }
  }

  private fun stopWithMessage(@StringRes message: Int) {
    if (closing) return
    Toast.makeText(this, message, Toast.LENGTH_LONG).show()
    endLesson()
  }

  private fun endLesson() {
    closeLesson()
    finish()
  }

  private fun closeLesson() {
    if (closing) return
    closing = true
    delivery.cancel()
    camera?.close()
    speech.cancel()
    voice?.stop()
    voice?.shutdown()
    wire?.close()
    scope.cancel()
    if (active) {
      active = false
      val attempts = scores.snapshot()
      val report = LessonReport(started, (SystemClock.elapsedRealtime() - clock) / 1000, turn, delivery.displayed, 0,
        scores.topic, guided, attempts.lastOrNull(), attempts, "phone_stand", lessonId = lessonId,
        displayed = delivery.displayed, heard = delivery.heard)
      val journal = record
      if (journal == null) report.save(settings(this)) else {
        LearningRecord.save(journal, report)
        LearningRecord.syncPending(applicationContext)
      }
    }
  }

  override fun onResume() {
    super.onResume()
    resumed = true
    if (!closing) {
      camera?.open()
      speech.setForeground(true)
    }
  }

  override fun onPause() {
    resumed = false
    // Permission prompts and translucent activities can pause us without a stop.
    camera?.close()
    speech.setForeground(false)
    stopVoice()
    super.onPause()
  }

  override fun onStop() { super.onStop(); closeLesson(); finish() }
  override fun onDestroy() { closeLesson(); super.onDestroy() }

}
