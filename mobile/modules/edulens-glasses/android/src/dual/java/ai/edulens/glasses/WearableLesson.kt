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
import java.util.UUID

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
  private val inLesson get() = state.phase == "live" || state.phase == "paused"
  private var openingQuestion: String? = null
  private var previous = ""
  private var turnTopic: String? = null
  private var turnGuided = false
  private var guided = false
  private var delivery = ReplyDelivery()
  private var scores = LessonScores(practiceTopics)
  private var modelHidden = false
  private var playing = ""
  private var lastSpoken = ""
  private var spokenAt = 0L
  private val wordBreak = Regex("""[^\p{L}\p{N}]+""")
  private val pauseCommands = setOf("stop talking", "hold on", "wait")
  private val canShow get() = visualsEnabled && Wearables.devicesMetadata[device]?.value?.isDisplayCapable() == true

  private fun publish(value: LessonStatus) { state = value; onStatus(state) }
  private suspend fun speak(text: String) {
    // Avoid speaking the literal stop command, including in the options after a
    // scored answer. The echo filter would otherwise suppress an immediate "End lesson".
    val spoken = text.replace("“end lesson”", "the word end followed by the word lesson", ignoreCase = true)
    playing = normalize(spoken)
    try { voice.say(spoken) }
    catch (e: TimeoutCancellationException) {
      throw IllegalStateException("Glasses playback timed out. Check the selected speakers and the offline Android voice.", e)
    } finally { lastSpoken = playing; playing = ""; spokenAt = SystemClock.elapsedRealtime() }
  }
  private fun normalize(text: String) = text.lowercase().replace(wordBreak, " ").trim()

  private fun isPlayback(words: String, partial: Boolean): Boolean {
    val recent = if (SystemClock.elapsedRealtime() - spokenAt < 1600) lastSpoken else ""
    if (words.isEmpty() || words == playing || words == recent) return true
    val playback = "$recent $playing".trim()
    val ending = words == "end lesson" || words == "end the lesson" || tutorName.isTurnOff(words)
    return (partial || playing.isNotEmpty() || ending) && " $words " in " $playback "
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
              if (inLesson && playing.isNotEmpty() && interruption) invalidateTurn()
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
                "live", "paused" -> ask(question)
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

  private suspend fun announce(text: String, forTurn: Int? = null) {
    audio?.cancelAndJoin()
    if (forTurn != null && turn != forTurn) return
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

  private suspend fun invalidateTurn(): Int {
    val id = ++turn
    delivery.cancel()
    turnTopic = null
    link?.cancelTurn()
    phrases?.cancel()
    phrases = null
    audio?.cancelAndJoin()
    cue?.cancelAndJoin()
    clearCue()
    return id
  }

  private suspend fun clearCue() {
    try { withTimeoutOrNull(500) { display?.clearDisplay() } }
    catch (e: CancellationException) { throw e }
    catch (_: Exception) { /* The lens may have already disconnected. */ }
  }

  private suspend fun ask(text: String, announceCamera: Boolean = false) {
    val id = invalidateTurn()
    if (turn != id || !inLesson) return
    previous = ""
    turnGuided = false
    delivery.begin(id)
    listenForReply(id, announceCamera)
    publish(state.copy(questions = state.questions + 1))
    link?.ask(id, text)
  }

  private fun listenForReply(id: Int, announceCamera: Boolean = false) {
    val queue = Channel<String>(5)
    phrases = queue
    audio = scope.launch {
      val heard = mutableListOf<String>()
      if (announceCamera) speak("Camera on.")
      delivery.playbackStarted(id)
      for (phrase in queue) { speak(phrase); heard.add(phrase) }
      if (heard.isNotEmpty() && delivery.playbackFinished(id)) {
        previous = heard.joinToString(" ")
        scores.practice(id, turnTopic)
        guided = guided || turnGuided
        link?.heard(id)
        publish(state.copy(answers = delivery.heard))
      }
    }
  }

  private suspend fun streamCamera(wire: LessonLink, firstFrame: CompletableDeferred<Unit>) {
    val camera = session.addCamera(StreamConfiguration(videoQuality = VideoQuality.MEDIUM, frameRate = 15, compressVideo = true)).getOrThrow()
    try {
      coroutineScope {
        val stream = camera.stream
        launch(Dispatchers.Default, start = CoroutineStart.UNDISPATCHED) {
          stream.videoStream.collect { frame ->
            check(frame.isCompressed) { "The glasses need to supply compressed video." }
            wire.frame(frame.buffer)
            if (!frame.isCodecConfig) firstFrame.complete(Unit)
          }
        }
        launch { error("Glasses camera interrupted. ${stream.errorStream.first().description}") }
        stream.start().getOrThrow()
        firstFrame.await()
        stream.state.first { it == StreamState.CLOSED || it == StreamState.STOPPED || it == StreamState.PAUSED }
        error("Glasses camera stopped.")
      }
    } finally {
      withContext(NonCancellable) {
        try { camera.stop() } finally { session.removeCamera() }
      }
    }
  }

  private suspend fun runLesson() {
    val lessonId = UUID.randomUUID().toString()
    val started = System.currentTimeMillis()
    val clock = SystemClock.elapsedRealtime()
    var wasLive = false
    var problem = ""
    try {
      coroutineScope {
        val history = withContext(Dispatchers.IO) { lastAttempts() }
        val wire = LessonLink(endpoint, canShow, history, stage, goal, scores)
        link = wire
        try {
          val hello = withTimeout(10000) { wire.events.receive() }
          check(hello.optString("type") == "ready") { hello.optString("text", "The vision tutor is unavailable.") }
          val firstFrame = CompletableDeferred<Unit>()
          val capture = launch { streamCamera(wire, firstFrame) }
          try {
            withTimeout(15000) { firstFrame.await() }
            wasLive = true
            publish(state.copy(phase = "live"))
            val question = openingQuestion
            openingQuestion = null
            if (question == null) announce("Camera on. Lesson started.") else ask(question, announceCamera = true)
            for (event in wire.events) {
              if (event.optBoolean("paused") && state.phase == "live") {
                val pausedTurn = turn
                publish(state.copy(phase = "paused"))
                previous = ""
                delivery.playbackStopped()
                phrases?.cancel()
                phrases = null
                capture.cancel()
                audio?.cancelAndJoin()
                cue?.cancelAndJoin()
                clearCue()
                capture.join()
                if (delivery.receiving(pausedTurn)) listenForReply(pausedTurn)
              }
              handle(event)
            }
            error("The tutor disconnected.")
          } finally { withContext(NonCancellable) { capture.cancelAndJoin() } }
        } finally {
          wire.close()
          link = null
        }
      }
    } catch (e: TimeoutCancellationException) {
      problem = "The lesson could not connect. Check your glasses and the tutor server."
    } catch (e: CancellationException) { throw e }
    catch (e: Exception) {
      problem = e.message ?: "The lesson stopped. Check your glasses and the tutor server."
    } finally {
      withContext(NonCancellable) {
        turn++
        delivery.cancel()
        phrases?.cancel(); phrases = null
        if (wasLive) audio?.cancelAndJoin()
        cue?.cancelAndJoin()
        if (display != null) { clearCue(); session.removeDisplay() }
        display = null
        if (wasLive) {
          val attempts = scores.snapshot()
          onReport(LessonReport(started, (SystemClock.elapsedRealtime() - clock) / 1000,
            state.questions, state.answers, state.cues, scores.topic, guided, attempts.lastOrNull(), attempts,
            lessonId = lessonId, displayed = delivery.displayed, heard = delivery.heard))
        }
        previous = ""
        turnTopic = null
        guided = false
        delivery = ReplyDelivery()
        scores = LessonScores(practiceTopics)
        modelHidden = false
        openingQuestion = null
        lesson = null
        publish(LessonStatus("armed", issue = problem))
      }
    }
    if (problem.isNotBlank()) announce("The lesson could not continue. Check your glasses and the tutor server.")
  }

  private suspend fun handle(event: JSONObject) {
    val id = event.opt("id") as? Int ?: return
    val type = event.optString("type")
    if (!delivery.receiving(id) || (state.phase == "paused" && !event.optBoolean("paused") && type != "notice")) return
    when (type) {
      "say" -> phrases?.send(event.getString("text"))
      "done" -> {
        delivery.complete(id)
        turnTopic = event.optString("practice").takeIf { it in practiceTopics }
        turnGuided = event.optBoolean("guided")
        phrases?.close()
      }
      "notice" -> {
        delivery.cancel()
        previous = ""
        phrases?.cancel()
        phrases = null
        cue?.cancelAndJoin()
        clearCue()
        if (turn == id) announce(event.getString("text"), forTurn = id)
      }
      "visual" -> if (state.phase == "live" && canShow && !modelHidden) {
        cue?.cancelAndJoin()
        // A new question or a hide command can arrive while the old display closes.
        if (!delivery.receiving(id) || state.phase != "live" || modelHidden) return
        cue = scope.launch {
          try {
            val screen = display ?: session.addDisplay().getOrThrow().also { display = it }
            withTimeoutOrNull(3000) { screen.state.first { it == DisplayState.STARTED } } ?: return@launch
            // Speech may finish before the display does. A later turn, pause or hide still cancels the image.
            fun currentCue() = id == turn && state.phase == "live" && !modelHidden && canShow &&
              display === screen && screen.state.value == DisplayState.STARTED && session.state.value == DeviceSessionState.STARTED
            if (!currentCue()) return@launch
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
            val sent = sendFinalCue(::currentCue) {
              screen.sendContent {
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
            }
            if (sent) publish(state.copy(cues = state.cues + 1))
          } catch (e: CancellationException) { throw e } catch (_: Exception) { /* Spoken explanation is complete on its own. */ }
        }
      }
    }
  }
}
