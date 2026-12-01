package ai.edulens.glasses

import android.os.SystemClock
import com.meta.wearable.dat.camera.addCamera
import com.meta.wearable.dat.camera.removeCamera
import com.meta.wearable.dat.camera.types.StreamConfiguration
import com.meta.wearable.dat.camera.types.StreamState
import com.meta.wearable.dat.camera.types.VideoQuality
import com.meta.wearable.dat.core.Wearables
import com.meta.wearable.dat.core.selectors.SpecificDeviceSelector
import com.meta.wearable.dat.core.session.DeviceSession
import com.meta.wearable.dat.core.session.DeviceSessionState
import com.meta.wearable.dat.core.types.DeviceIdentifier
import com.meta.wearable.dat.core.types.Permission
import com.meta.wearable.dat.core.types.PermissionStatus
import com.meta.wearable.dat.display.Display
import com.meta.wearable.dat.display.addDisplay
import com.meta.wearable.dat.display.removeDisplay
import com.meta.wearable.dat.display.types.DisplayState
import com.meta.wearable.dat.display.views.Direction
import com.meta.wearable.dat.display.views.ImageSize
import com.meta.wearable.dat.display.views.TextStyle
import com.meta.wearable.dat.speech.addSpeech
import com.meta.wearable.dat.speech.removeSpeech
import com.meta.wearable.dat.speech.types.SpeechState
import com.meta.wearable.dat.speech.types.TranscriptionResult
import kotlinx.coroutines.*
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.filterNotNull
import kotlinx.coroutines.flow.first
import org.json.JSONObject

internal data class LessonStatus(val phase: String, val questions: Int = 0, val answers: Int = 0, val cues: Int = 0, val issue: String = "")

internal class WearableLesson(
  private val device: DeviceIdentifier,
  private val tutorName: TutorCallName,
  private val visualsEnabled: Boolean,
  private val voice: LessonVoice,
  private val onStatus: (LessonStatus) -> Unit,
  private val onReport: (LessonReport) -> Unit,
  private val endpoint: String,
  private val practiceTopics: Set<String>,
  private val lastAttempts: () -> org.json.JSONArray,
  private val stage: String?,
  private val goal: String?,
  private var slower: Boolean,
) {
  private lateinit var scope: CoroutineScope
  private lateinit var session: DeviceSession
  private var lesson: Job? = null
  private var audio: Job? = null
  private var cue: Job? = null
  private var link: LessonLink? = null
  private var display: Display? = null
  private var phrases: Channel<String>? = null
  private var state = LessonStatus("connecting")
  private var turn = 0
  private var lastCheckTurn = 0
  private var openingQuestion: String? = null
  private var previous = ""
  private var turnTopic: String? = null
  private var lastTopic: String? = null
  private var turnGuided = false
  private var guided = false
  private val attempts = mutableListOf<FractionCheck>()
  private var modelHidden = false
  private var playing = ""
  private var lastSpoken = ""
  private var spokenAt = 0L
  private val wordBreak = Regex("""[^\p{L}\p{N}]+""")
  private val pauseCommands = setOf("stop talking", "hold on", "wait")
  private val canShow get() = visualsEnabled && Wearables.devicesMetadata[device]?.value?.isDisplayCapable() == true

  private fun publish(value: LessonStatus) { state = value; onStatus(state) }
  private suspend fun speak(text: String) {
    playing = normalize(text)
    try { voice.say(text) }
    catch (e: TimeoutCancellationException) {
      throw IllegalStateException("Glasses playback timed out. Check the selected speakers and the offline Android voice.", e)
    } finally { lastSpoken = playing; playing = ""; spokenAt = SystemClock.elapsedRealtime() }
  }
  private fun normalize(text: String) = text.lowercase().replace(wordBreak, " ").trim()

  private fun isPlayback(words: String, partial: Boolean): Boolean {
    val recent = if (SystemClock.elapsedRealtime() - spokenAt < 1600) lastSpoken else ""
    if (words.isEmpty() || words == playing || words == recent) return true
    val playback = "$recent $playing".trim()
    return (partial || playing.isNotEmpty()) && " $words " in " $playback "
  }

  suspend fun run() = coroutineScope {
    scope = this
    check(listOf(Permission.CAMERA, Permission.MICROPHONE).all {
      Wearables.checkPermissionStatus(it).getOrNull() == PermissionStatus.Granted
    }) { "Allow the glasses camera and microphone in Meta AI." }
    session = Wearables.createSession(SpecificDeviceSelector(device)).getOrThrow()
    try {
      session.start()
      withTimeout(15000) { session.state.first { it == DeviceSessionState.STARTED } }
      val speech = session.addSpeech().getOrThrow()
      try {
        val input = Channel<TranscriptionResult>(12)
        val children = mutableListOf<Job>()
        children += launch { session.state.first { it == DeviceSessionState.STOPPED || it == DeviceSessionState.PAUSED }; error("Glasses disconnected or paused.") }
        children += launch(start = CoroutineStart.UNDISPATCHED) {
          speech.transcriptions.filterNotNull().collect { if (it.text.isNotBlank()) input.send(it) }
        }
        children += launch { val e = speech.errors.filterNotNull().first(); error("Glasses speech unavailable. ${e.description}") }
        try {
          speech.start().getOrThrow()
          withTimeout(12000) { speech.state.first { it == SpeechState.STARTED } }
          children += launch {
            speech.state.collect { if (it == SpeechState.STOPPED && isActive) speech.start().getOrThrow() }
          }
          publish(LessonStatus("armed"))
          announce("Ready.")
          for (result in input) {
            val text = result.text.trim()
            if (isPlayback(normalize(text), partial = !result.isFinal)) continue
            val addressed = tutorName.addressedQuestion(text)
            val question = (addressed ?: text).trim().take(1000)
            val command = normalize(question)
            if (!result.isFinal) {
              val interruption = addressed != null || command in pauseCommands || ' ' in command
              if (state.phase == "live" && playing.isNotEmpty() && interruption) invalidateTurn()
              continue
            }
            if (tutorName.isTurnOff(text) || (addressed != null && tutorName.isTurnOff(addressed))) break
            when (command) {
              "" -> continue
              "start lesson", "start a lesson" -> beginLesson(null)
              "end lesson", "end the lesson" -> if (lesson != null) { lesson?.cancelAndJoin(); announce("Lesson ended. Camera off.") }
              "pause camera", "pause the camera" -> if (lesson != null) { lesson?.cancelAndJoin(); announce("Camera off. Start a new lesson when you are ready.") }
              "hide model", "hide the model", "hide visuals" -> if (lesson != null) { modelHidden = true; cue?.cancelAndJoin(); clearCue() }
              "slow down", "slow down the model", "normal speed" -> if (lesson != null) {
                slower = command != "normal speed"
                voice.setSlow(slower)
                if (command == "slow down the model" && state.phase == "live") ask("replay the model")
                else announce(if (slower) "Slower pace." else "Normal speed.")
              }
              "show the model", "replay the model", "show the bar" -> if (state.phase == "live") { modelHidden = false; ask(question) }
              in pauseCommands -> if (lesson != null) { openingQuestion = null; invalidateTurn() }
              "repeat", "repeat that", "say that again" -> if (lesson != null && previous.isNotEmpty()) { invalidateTurn(); announce(previous) }
              else -> when (state.phase) {
                "armed" -> if (addressed != null) beginLesson(question)
                "starting" -> openingQuestion = listOfNotNull(openingQuestion, question).joinToString(" ").take(1000)
                "live" -> ask(question)
              }
            }
          }
        } finally {
          children.forEach { it.cancel() }
          input.cancel()
          withContext(NonCancellable) { lesson?.cancelAndJoin(); audio?.cancelAndJoin() }
        }
      } finally { speech.stop(); session.removeSpeech() }
    } finally { session.stop() }
  }

  private suspend fun announce(text: String) {
    audio?.cancelAndJoin()
    audio = scope.launch { speak(text) }
  }

  private fun beginLesson(question: String?) {
    if (lesson != null) return
    openingQuestion = question
    publish(LessonStatus("starting"))
    val job = scope.launch(start = CoroutineStart.LAZY) { runLesson() }
    lesson = job
    job.start()
  }

  private suspend fun invalidateTurn() {
    turn++
    turnTopic = null
    link?.cancelTurn()
    phrases?.cancel()
    phrases = null
    audio?.cancelAndJoin()
    cue?.cancelAndJoin()
    clearCue()
  }

  private suspend fun clearCue() {
    try { withTimeoutOrNull(500) { display?.clearDisplay() } }
    catch (e: CancellationException) { throw e }
    catch (_: Exception) { /* The lens may have already disconnected. */ }
  }

  private suspend fun ask(text: String, announceCamera: Boolean = false) {
    invalidateTurn()
    previous = ""
    turnGuided = false
    val id = turn
    val queue = Channel<String>(5)
    phrases = queue
    publish(state.copy(questions = state.questions + 1))
    audio = scope.launch {
      val heard = mutableListOf<String>()
      if (announceCamera) speak("Camera on.")
      for (phrase in queue) { speak(phrase); heard.add(phrase) }
      if (heard.isNotEmpty() && id == turn) {
        previous = heard.joinToString(" ")
        turnTopic?.let { lastTopic = it }
        guided = guided || turnGuided
        link?.heard(id)
        publish(state.copy(answers = state.answers + 1))
      }
    }
    link?.ask(id, text)
  }

  private suspend fun runLesson() {
    val started = System.currentTimeMillis()
    val clock = SystemClock.elapsedRealtime()
    var wasLive = false
    var problem = ""
    try {
      coroutineScope {
        val history = withContext(Dispatchers.IO) { lastAttempts() }
        val wire = LessonLink(endpoint, canShow, history, stage, goal)
        link = wire
        try {
          val hello = withTimeout(10000) { wire.events.receive() }
          check(hello.optString("type") == "ready") { hello.optString("text", "The vision tutor is unavailable.") }
          val camera = session.addCamera(StreamConfiguration(videoQuality = VideoQuality.MEDIUM, frameRate = 15, compressVideo = true)).getOrThrow()
          try {
            val stream = camera.stream
            val first = CompletableDeferred<Unit>()
            val frames = launch(Dispatchers.Default, start = CoroutineStart.UNDISPATCHED) {
              stream.videoStream.collect { frame ->
                check(frame.isCompressed) { "The glasses need to supply compressed video." }
                wire.frame(frame.buffer)
                if (!frame.isCodecConfig) first.complete(Unit)
              }
            }
            val faults = launch { error("Glasses camera interrupted. ${stream.errorStream.first().description}") }
            try {
              stream.start().getOrThrow()
              withTimeout(15000) { first.await() }
              val closed = launch { stream.state.first { it == StreamState.CLOSED || it == StreamState.STOPPED || it == StreamState.PAUSED }; error("Glasses camera stopped.") }
              try {
                wasLive = true
                publish(state.copy(phase = "live"))
                val question = openingQuestion
                openingQuestion = null
                if (question == null) announce("Camera on. Lesson started.") else ask(question, announceCamera = true)
                for (event in wire.events) handle(event)
                error("The tutor disconnected.")
              } finally { closed.cancel() }
            } finally { frames.cancel(); faults.cancel() }
          } finally { camera.stop(); session.removeCamera() }
        } finally { wire.close(); link = null }
      }
    } catch (e: TimeoutCancellationException) {
      problem = "The lesson could not connect. Check your glasses and the tutor server."
    } catch (e: CancellationException) { throw e }
    catch (e: Exception) {
      problem = e.message ?: "The lesson stopped. Check your glasses and the tutor server."
    } finally {
      withContext(NonCancellable) {
        turn++
        phrases?.cancel(); phrases = null
        if (wasLive) audio?.cancelAndJoin()
        cue?.cancelAndJoin()
        if (display != null) { clearCue(); session.removeDisplay() }
        display = null
        if (wasLive) onReport(LessonReport(started, (SystemClock.elapsedRealtime() - clock) / 1000, state.questions, state.answers, state.cues, lastTopic, guided, attempts.lastOrNull(), attempts.toList()))
        previous = ""
        lastTopic = null
        turnTopic = null
        guided = false
        attempts.clear()
        modelHidden = false
        openingQuestion = null
        lesson = null
        publish(LessonStatus("armed", issue = problem))
      }
    }
    if (problem.isNotBlank()) announce("The lesson could not continue. Check your glasses and the tutor server.")
  }

  private suspend fun handle(event: JSONObject) {
    val id = event.optInt("id", -1)
    val type = event.optString("type")
    val topic = event.optString("practice").takeIf { it in practiceTopics }
    // A completed score can arrive just after speech interrupts this turn's playback.
    if ((type == "say" || type == "done") && id > lastCheckTurn && id <= turn) {
      FractionCheck.read(event.optJSONObject("check"))?.let { check ->
        if (check.result == "asked" || attempts.lastOrNull()?.item != check.item) attempts.add(check)
        else attempts[attempts.lastIndex] = check
        lastTopic = topic ?: lastTopic ?: "equivalent_fractions"
        lastCheckTurn = id
      }
    }
    if (id != turn) return
    when (type) {
      "say" -> phrases?.send(event.getString("text"))
      "done" -> {
        turnTopic = topic
        turnGuided = event.optBoolean("guided")
        phrases?.close()
      }
      "notice" -> { phrases?.cancel(); phrases = null; announce(event.getString("text")) }
      "visual" -> if (canShow && !modelHidden) {
        cue?.cancelAndJoin()
        cue = scope.launch {
          try {
            val screen = display ?: session.addDisplay().getOrThrow().also { display = it }
            withTimeoutOrNull(3000) { screen.state.first { it == DisplayState.STARTED } } ?: return@launch
            val lines = event.getJSONArray("lines")
            val equivalent = event.optBoolean("equivalentBars")
            if (equivalent) {
              val first = screen.sendContent {
                flexBox(direction = Direction.COLUMN, gap = 8, padding = 16) {
                  text("One half", style = TextStyle.HEADING)
                  image(bitmap = fractionBars(false), sizePreset = ImageSize.FILL)
                  text("1/2")
                }
              }
              if (first.getOrNull() == true) delay(if (slower) 4200 else 1800)
            }
            val sent = screen.sendContent {
              flexBox(direction = Direction.COLUMN, gap = 8, padding = 16) {
                text(event.getString("title"), style = TextStyle.HEADING)
                if (equivalent) image(bitmap = fractionBars(true), sizePreset = ImageSize.FILL)
                event.optJSONObject("fraction")?.let { fraction ->
                  val parts = fraction.optInt("parts")
                  val shaded = fraction.optInt("shaded", -1)
                  if (parts in 1..8 && shaded in 0..parts) text("■".repeat(shaded) + "□".repeat(parts - shaded))
                }
                for (i in 0 until minOf(3, lines.length())) text(lines.getString(i))
              }
            }
            if (sent.getOrNull() == true) publish(state.copy(cues = state.cues + 1))
          } catch (e: CancellationException) { throw e } catch (_: Exception) { /* Spoken explanation is complete on its own. */ }
        }
      }
    }
  }
}
