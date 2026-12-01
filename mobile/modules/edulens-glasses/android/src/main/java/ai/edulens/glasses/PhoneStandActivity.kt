package ai.edulens.glasses

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.speech.*
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.view.SurfaceView
import android.view.WindowManager
import android.widget.*
import kotlinx.coroutines.*
import java.util.Locale

class PhoneStandActivity : Activity() {
  private val scope = MainScope()
  private val record by lazy { LearningRecord.selected(this) }
  private var wire: LessonLink? = null
  private var camera: PhoneStandCamera? = null
  private var voice: TextToSpeech? = null
  private var voiceReady = false
  private var recognizer: SpeechRecognizer? = null
  private lateinit var status: TextView
  private lateinit var query: EditText
  private lateinit var send: Button
  private lateinit var listen: Button
  private var turn = 0
  private var answers = 0
  private var active = false
  private var started = 0L
  private var clock = 0L
  private var guided = false
  private var topic: String? = null
  private val attempts = mutableListOf<FractionCheck>()
  private val response = mutableListOf<String>()
  private var closing = false

  override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(savedInstanceState)
    window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
    val layout = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(32, 32, 32, 32) }
    status = TextView(this).apply { text = "Point the rear camera at your worksheet. Connecting…" }
    val preview = SurfaceView(this).apply { contentDescription = "Live worksheet camera preview" }
    layout.addView(preview, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
    query = EditText(this).apply { hint = "Ask a question or enter your answer"; setSingleLine() }
    send = Button(this).apply { text = "Send"; isEnabled = false; setOnClickListener { ask(query.text.toString()) } }
    listen = Button(this).apply { text = "Speak"; isEnabled = false; setOnClickListener { startListening() } }
    listOf(status, query, send, listen, Button(this).apply {
      text = "End lesson"; setOnClickListener { endLesson() }
    }).forEach(layout::addView)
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
      override fun onDone(id: String?) { runOnUiThread { if (active && id == turn.toString()) wire?.heard(turn) } }
    })
    scope.launch {
      try {
        val history = withContext(Dispatchers.IO) { priorAttempts(this@PhoneStandActivity, record) }
        val link = LessonLink("ws://127.0.0.1:8000/api/v1/glasses/live", false, history,
          profile?.optString("stage"), profile?.optString("goal"), "phone_stand")
        wire = link
        check(withTimeout(10000) { link.events.receive() }.optString("type") == "ready")
        camera = PhoneStandCamera(preview, { bytes ->
          link.frame(bytes)
          if (!active) {
            started = System.currentTimeMillis()
            clock = SystemClock.elapsedRealtime()
            active = true
            send.isEnabled = true
            listen.isEnabled = Build.VERSION.SDK_INT >= 31 && SpeechRecognizer.isOnDeviceRecognitionAvailable(this@PhoneStandActivity)
              && checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
            status.text = "Camera on. Ask about the page or say “use the example”."
          }
        }, { stopWithMessage("The phone camera stopped. Check camera access and start a new lesson.") })
        camera?.open()
        for (event in link.events) {
          if (event.optInt("id", -1) != turn) continue
          when (event.optString("type")) {
            "say" -> response.add(event.getString("text"))
            "notice" -> status.text = event.getString("text")
            "done" -> {
              val words = response.joinToString(" ")
              status.text = words
              if (voiceReady) voice?.speak(words, TextToSpeech.QUEUE_FLUSH, null, turn.toString()) else link.heard(turn)
              answers++
              guided = guided || event.optBoolean("guided")
              if (event.has("practice")) topic = event.getString("practice")
              FractionCheck.read(event.optJSONObject("check"))?.let { check ->
                if (check.result == "asked" || attempts.lastOrNull()?.item != check.item) attempts.add(check)
                else attempts[attempts.lastIndex] = check
              }
            }
          }
        }
        stopWithMessage("The tutor disconnected.")
      } catch (e: CancellationException) { if (e is TimeoutCancellationException) stopWithMessage("The tutor connection timed out.") else throw e }
      catch (_: Exception) { stopWithMessage("Could not start or continue this lesson. Check the rear camera and the tutor connection.") }
    }
  }

  private fun ask(input: String) {
    val words = input.trim().take(1000)
    if (closing || !active || words.isEmpty()) return
    if (Regex("""end\s+(?:the\s+)?lesson[.!?]*""", RegexOption.IGNORE_CASE).matches(words)) {
      endLesson()
      return
    }
    voice?.stop()
    recognizer?.cancel()
    query.text.clear()
    response.clear()
    status.text = "Waiting for the tutor…"
    try { wire?.ask(++turn, words) } catch (_: Exception) { stopWithMessage("The tutor disconnected.") }
  }

  private fun startListening() {
    if (Build.VERSION.SDK_INT < 31 || !active) return
    voice?.stop()
    val speech = recognizer ?: SpeechRecognizer.createOnDeviceSpeechRecognizer(this).also { recognizer = it }
    speech.setRecognitionListener(object : RecognitionListener {
      override fun onResults(results: Bundle) { results.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()?.let(::ask) }
      override fun onError(code: Int) { if (active) status.text = "Try speaking again, or type your question." }
      override fun onReadyForSpeech(params: Bundle?) { status.text = "Listening…" }
      override fun onBeginningOfSpeech() {}
      override fun onEndOfSpeech() {}
      override fun onRmsChanged(rms: Float) {}
      override fun onBufferReceived(buffer: ByteArray?) {}
      override fun onPartialResults(results: Bundle?) {}
      override fun onEvent(eventType: Int, params: Bundle?) {}
    })
    speech.startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
      .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
      .putExtra(RecognizerIntent.EXTRA_LANGUAGE, Locale.US.toLanguageTag()))
  }

  private fun stopWithMessage(message: String) {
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
    camera?.close()
    recognizer?.destroy()
    voice?.stop()
    voice?.shutdown()
    wire?.close()
    scope.cancel()
    if (active) {
      active = false
      val report = LessonReport(started, (SystemClock.elapsedRealtime() - clock) / 1000, turn, answers, 0,
        topic, guided, attempts.lastOrNull(), attempts.toList(), "phone_stand")
      val journal = record
      if (journal == null) report.save(settings(this)) else {
        LearningRecord.save(journal, report)
        LearningRecord.syncPending(applicationContext)
      }
    }
  }

  override fun onStop() { super.onStop(); closeLesson(); finish() }
  override fun onDestroy() { closeLesson(); super.onDestroy() }
}
