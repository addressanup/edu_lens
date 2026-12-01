package ai.edulens.glasses

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.webkit.WebView
import android.widget.FrameLayout
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.meta.wearable.dat.core.Wearables
import com.meta.wearable.dat.core.types.Permission
import com.meta.wearable.dat.core.types.PermissionStatus
import com.meta.wearable.dat.core.types.WearablesError
import com.meta.wearable.dat.mockdevice.MockDeviceKit
import com.meta.wearable.dat.mockdevice.api.GlassesModel
import com.meta.wearable.dat.mockdevice.api.MockDeviceKitConfig
import java.io.File
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.atomic.AtomicInteger
import kotlinx.coroutines.*
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okio.ByteString
import org.json.JSONObject
import org.junit.*
import org.junit.runner.RunWith

private const val EXPLANATION = "Splitting both halves gives four equal pieces."
private const val GUIDED = "Imagine one bar with half shaded. Cut each half in two. The shaded part now covers two of four equal pieces."

class LessonTestActivity : Activity()

internal class TestLessonService : LessonService() {
  companion object {
    val spoken = CopyOnWriteArrayList<String>()
    @Volatile var holdPhrase: String? = null
    @Volatile var interrupted = false
    lateinit var endpoint: String
  }
  override val lessonEndpoint get() = endpoint
  override fun speakerFor(address: String) = object : LessonVoice {
    override suspend fun say(text: String) {
      spoken += text
      if (text == holdPhrase) {
        holdPhrase = null
        try { awaitCancellation() } finally { interrupted = true }
      }
    }
  }
}

@RunWith(AndroidJUnit4::class)
class WearableLessonTest {
  private val instrumentation = InstrumentationRegistry.getInstrumentation()
  private val context: Context = instrumentation.targetContext.applicationContext
  private val kit by lazy { MockDeviceKit.getInstance(context) }

  @Before fun allowNearbyDevices() {
    if (Build.VERSION.SDK_INT >= 31) instrumentation.uiAutomation.grantRuntimePermission(context.packageName, Manifest.permission.BLUETOOTH_CONNECT)
  }

  private fun testPair(model: GlassesModel, display: Boolean) = runBlocking {
    val init = Wearables.initialize(context)
    if (init.errorOrNull() != WearablesError.ALREADY_INITIALIZED) init.getOrThrow()
    kit.enable(MockDeviceKitConfig(initiallyRegistered = true, initialPermissionsGranted = true))
    try { exercise(model, display) } finally { kit.disable() }
  }

  @Test fun displaylessGlasses() = testPair(GlassesModel.RAYBAN_META, false)
  @Test fun displayGlasses() = testPair(GlassesModel.META_RAYBAN_DISPLAY, true)

  @Test fun reportDeletionKeepsSetupAndNewerLessons() {
    val prefs = context.getSharedPreferences("test-report-upgrade", Context.MODE_PRIVATE)
    prefs.edit().clear().putString(TutorCallName.KEY, "Nova").putString("report",
      """{"started":101,"seconds":24,"questions":2,"answers":1,"cues":0}""").commit()
    val old = requireNotNull(LessonReport.read(prefs))
    Assert.assertNull(old.practice)
    val latest = old.copy(started = 202, practice = "fractions")
    latest.save(prefs)
    Assert.assertFalse(LessonReport.delete(prefs, old.started))
    Assert.assertEquals(latest, LessonReport.read(prefs))
    Assert.assertTrue(LessonReport.delete(prefs, latest.started))
    Assert.assertNull(LessonReport.read(prefs))
    Assert.assertFalse(LessonReport.delete(prefs, latest.started))
    Assert.assertEquals("Nova", TutorCallName.saved(prefs).value)
    prefs.edit().putString("report", "{").commit()
    Assert.assertNull(LessonReport.read(prefs))
  }

  @Test fun callNameMatchesWholeSpokenNames() {
    val name = requireNotNull(TutorCallName.parse("  Coach   Maya  "))
    Assert.assertEquals("Coach Maya", name.value)
    Assert.assertEquals("where do I start?", name.addressedQuestion("Hey, COACH MAYA, where do I start?"))
    Assert.assertNull(name.addressedQuestion("Coach Mayan, explain this"))
    Assert.assertNull(name.addressedQuestion("I asked Coach Maya to help"))
    Assert.assertFalse(name.isTurnOff("turn off Coach Maya tomorrow"))
    val accentedName = requireNotNull(TutorCallName.parse("Ana-María"))
    Assert.assertEquals("help?", accentedName.addressedQuestion("Ana Mari\u0301a, help?"))
    val apostrophe = requireNotNull(TutorCallName.parse("O’Neil"))
    Assert.assertTrue(apostrophe.isTurnOff("Turn off O'Neil!"))
    val default = requireNotNull(TutorCallName.parse("edulens"))
    Assert.assertEquals("help?", default.addressedQuestion("Hey Edu Lens, help?"))
    for (invalid in listOf(" ", "...", "123", "Nova.*", "a".repeat(41))) Assert.assertNull(TutorCallName.parse(invalid))
  }

  private suspend fun exercise(model: GlassesModel, expectDisplay: Boolean) = coroutineScope {
    val device = kit.pairGlasses(model).getOrThrow()
    device.powerOn(); device.don(); device.unfold()
    val file = File(context.cacheDir, "lesson-feed.mp4")
    instrumentation.context.assets.open("equivalent-fractions.mp4").use { i -> file.outputStream().use { o -> i.copyTo(o) } }
    device.services.camera.setCameraFeed(Uri.fromFile(file))
    kit.permissions.set(Permission.CAMERA, PermissionStatus.Granted)
    kit.permissions.set(Permission.MICROPHONE, PermissionStatus.Granted)
    val spoken = TestLessonService.spoken
    spoken.clear()
    TestLessonService.holdPhrase = null
    TestLessonService.interrupted = false
    val commands = CopyOnWriteArrayList<String>()
    val states = CopyOnWriteArrayList<LessonStatus>()
    val prefs = settings(context)
    val preferences = prefs.edit().remove("report").putString("device", device.deviceIdentifier.identifier).putBoolean("visuals", true)
    if (expectDisplay) preferences.remove(TutorCallName.KEY) else preferences.putString(TutorCallName.KEY, "Coach Maya")
    preferences.commit()
    val packets = AtomicInteger()
    val server = MockWebServer()
    val handshake = MockResponse().setHeadersDelay(350, java.util.concurrent.TimeUnit.MILLISECONDS)
    server.enqueue(handshake.withWebSocketUpgrade(object : WebSocketListener() {
      override fun onClosing(socket: WebSocket, code: Int, reason: String) { socket.close(code, null) }
      override fun onMessage(socket: WebSocket, bytes: ByteString) { if (bytes.size > 0) packets.incrementAndGet() }
      override fun onMessage(socket: WebSocket, text: String) {
        val event = JSONObject(text)
        when (event.getString("type")) {
          "start" -> { Assert.assertEquals("fractions", event.getString("lesson")); Assert.assertEquals(expectDisplay, event.getBoolean("visuals")); socket.send("""{"type":"ready"}""") }
          "ask" -> {
            commands += event.getString("text")
            val id = event.getInt("id")
            val done = JSONObject().put("type", "done").put("id", id)
            val question = event.getString("text").lowercase()
            val phrase = when {
              commands.size == 1 -> "I read one half and two quarters. Is that right?"
              question == "yes" -> {
                done.put("practice", "equivalent_fractions").put("guided", true)
                if (expectDisplay) socket.send("""{"type":"visual","title":"One half equals two quarters","lines":["1/2 = 2/4"],"equivalentBars":true,"id":$id}""")
                GUIDED
              }
              question == "my turn" -> { done.put("check", JSONObject("""{"item":0,"result":"asked"}""")); "Three quarters is how many eighths?" }
              question == "give me a hint" -> "Give the number on your own, or end the check."
              question == "six eighths" -> { done.put("check", JSONObject("""{"item":0,"result":"matched"}""")); "How did you work it out?" }
              question == "i doubled both numbers" -> { done.put("check", JSONObject("""{"item":0,"result":"matched","reasoningStatus":"valid"}""")); "Your answer matched." }
              else -> EXPLANATION
            }
            val say = JSONObject().put("type","say").put("text",phrase).put("id",id)
            done.optJSONObject("check")?.let { say.put("check", it).put("practice", "equivalent_fractions") }
            socket.send(say.toString())
            socket.send(done.toString())
          }
        }
      }
    }))
    server.start()
    val external = InstrumentationRegistry.getArguments().getString("lessonEndpoint")
    TestLessonService.endpoint = external ?: server.url("/live").toString().replaceFirst("http:", "ws:")
    val service = Intent(context, TestLessonService::class.java)
    val activity = instrumentation.startActivitySync(Intent(context, LessonTestActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    val power = context.getSystemService(PowerManager::class.java)
    val capture = InstrumentationRegistry.getArguments().getString("captureEvidence") == "true"
    var preview: WebView? = null
    fun shell(command: String) {
      android.os.ParcelFileDescriptor.AutoCloseInputStream(instrumentation.uiAutomation.executeShellCommand(command)).use { it.readBytes() }
    }
    suspend fun waitFor(label: String, test: suspend () -> Boolean) {
      if (withTimeoutOrNull(18000) { while (!test()) delay(30); true } == null)
        throw AssertionError("Missing $label. States=$states; issue=${LessonService.issue}; voice=$spoken; packets=$packets; queries=$commands")
    }
    val monitor = launch(start = CoroutineStart.UNDISPATCHED) { LessonService.current.collect { states += it } }
    try {
      if (expectDisplay && capture) instrumentation.runOnMainSync {
        val view = device.services.display.createPreviewView(activity) as WebView
        view.setLayerType(android.view.View.LAYER_TYPE_SOFTWARE, null)
        val side = minOf(800, context.resources.displayMetrics.widthPixels)
        activity.setContentView(view, FrameLayout.LayoutParams(side, side))
        preview = view
      }
      waitFor("simulated glasses permissions") {
        listOf(Permission.CAMERA, Permission.MICROPHONE).all { Wearables.checkPermissionStatus(it).getOrNull() == PermissionStatus.Granted }
      }
      context.startForegroundService(service)
      waitFor("voice standby") { states.lastOrNull()?.phase == "armed" && device.services.speech.isListening }
      if (!expectDisplay) {
        shell("input keyevent KEYCODE_SLEEP")
        waitFor("locked phone") { !power.isInteractive }
      }
      device.services.speech.simulateTranscription("What is the next step?", isFinal = true, confidence = 1f)
      val callName = if (expectDisplay) "Edu Lens" else "Coach Maya"
      if (!expectDisplay) {
        for (unaddressed in listOf("EduLens, explain this.", "Coach Mayan, explain this.", "I asked Coach Maya to help.")) {
          device.services.speech.simulateTranscription(unaddressed, isFinal = true, confidence = 1f)
          delay(80)
          Assert.assertEquals("armed", states.last().phase)
        }
      }
      device.services.speech.simulateTranscription("Hey, $callName, what is the next step?", isFinal = false, confidence = 1f)
      delay(150)
      Assert.assertEquals("armed", states.last().phase)
      Assert.assertEquals(0, packets.get())
      val firstQuestion = if (expectDisplay) "After looking, why is one half the same as two quarters?" else "why is one half the same as two quarters?"
      val opening = if (expectDisplay) "Start lesson" else "Hey, $callName, $firstQuestion"
      device.services.speech.simulateTranscription(opening, isFinal = true, confidence = 1f)
      if (expectDisplay && external == null) {
        waitFor("camera starting") { states.last().phase == "starting" }
        device.services.speech.simulateTranscription("$callName, $firstQuestion", isFinal = true, confidence = 1f)
      }
      waitFor("continuous camera stream") { states.lastOrNull()?.phase == "live" && (external != null || packets.get() >= 4) }
      if (expectDisplay && external != null) {
        delay(2300) // Collect chronological views for the explicit-start case.
        device.services.speech.simulateTranscription("$callName, $firstQuestion", isFinal = true, confidence = 1f)
      }
      waitFor("automatic spoken reply") { states.lastOrNull()?.answers == 1 }
      if (external == null) Assert.assertEquals(listOf(firstQuestion), commands.toList())
      Assert.assertTrue(spoken.any { it.startsWith("Camera on.") })
      device.services.speech.simulateTranscription("Yes", isFinal = true, confidence = 1f)
      waitFor("confirmed equal-parts explanation") { states.last().answers == 2 && spoken.contains(GUIDED) }
      if (expectDisplay) waitFor("in-lens teaching cue") { states.lastOrNull()?.cues == 1 }
      else Assert.assertEquals(0, states.last().cues)
      preview?.let { view ->
        withTimeout(5000) {
          while (true) {
            val rendered = CompletableDeferred<String>()
            instrumentation.runOnMainSync { view.evaluateJavascript("document.body.innerText") { rendered.complete(it) } }
            if ("1/2 = 2/4" in rendered.await()) break
            delay(80)
          }
        }
        withTimeout(5000) {
          while (true) {
            val bitmap = withContext(Dispatchers.Main) {
              Bitmap.createBitmap(view.width, view.height, Bitmap.Config.ARGB_8888).also {
                val canvas = Canvas(it)
                canvas.drawColor(Color.BLACK)
                view.draw(canvas)
              }
            }
            val pixels = IntArray(bitmap.width * bitmap.height)
            bitmap.getPixels(pixels, 0, bitmap.width, 0, 0, bitmap.width, bitmap.height)
            val lit = pixels.count { Color.red(it) > 180 && Color.green(it) > 180 && Color.blue(it) > 180 }
            if (lit in 200 until pixels.size / 2) {
              File(context.getExternalFilesDir(null), "lens-preview.png").outputStream().use {
                bitmap.compress(Bitmap.CompressFormat.PNG, 100, it)
              }
              bitmap.recycle()
              break
            }
            bitmap.recycle()
            delay(80)
          }
        }
      }
      device.services.speech.simulateTranscription("Repeat that", isFinal = true, confidence = 1f)
      waitFor("spoken repeat") { spoken.count { it.startsWith(GUIDED) } >= 2 }
      if (!expectDisplay) {
        TestLessonService.holdPhrase = EXPLANATION
        device.services.speech.simulateTranscription("Explain the next step", isFinal = true, confidence = 1f)
        waitFor("reply in progress") { TestLessonService.holdPhrase == null }
        device.services.speech.simulateTranscription("both halves gives four equal pieces", isFinal = true, confidence = 1f)
        delay(100)
        Assert.assertFalse(TestLessonService.interrupted)
        device.services.speech.simulateTranscription("Why is that", isFinal = false, confidence = 1f)
        waitFor("tutor yields before the question is finished") { TestLessonService.interrupted }
        Assert.assertEquals(3, states.last().questions)
        device.services.speech.simulateTranscription("Why is that the next step?", isFinal = true, confidence = 1f)
        waitFor("interruption and follow-up") { TestLessonService.interrupted && states.last().answers == 3 }
      }
      val interruptScore = !expectDisplay && external == null
      for (utterance in listOf("My turn", "Give me a hint", "Six eighths", "I doubled both numbers")) {
        val before = states.last().answers
        val hold = interruptScore && utterance == "I doubled both numbers"
        if (hold) TestLessonService.holdPhrase = "Your answer matched."
        device.services.speech.simulateTranscription(utterance, isFinal = true, confidence = 1f)
        waitFor(utterance) { if (hold) TestLessonService.holdPhrase == null else states.last().answers == before + 1 }
        if (utterance == "My turn" && preview != null) {
          waitFor("visual cleared during independent practice") {
            val rendered = CompletableDeferred<String>()
            instrumentation.runOnMainSync { preview!!.evaluateJavascript("document.body.innerText") { rendered.complete(it) } }
            "1/2 = 2/4" !in rendered.await()
          }
        }
      }
      device.services.speech.simulateTranscription(if (expectDisplay) "Pause camera" else "End lesson", isFinal = true, confidence = 1f)
      waitFor("end and report") { prefs.contains("report") && states.last().phase == "armed" }
      val report = JSONObject(prefs.getString("report", null)!!)
      Assert.assertEquals(if (expectDisplay) 6 else 8, report.getInt("questions"))
      Assert.assertEquals(if (expectDisplay) 6 else if (interruptScore) 6 else 7, report.getInt("answers"))
      Assert.assertEquals(if (expectDisplay) 1 else 0, report.getInt("cues"))
      Assert.assertEquals("equivalent_fractions", report.getString("practice"))
      Assert.assertTrue(report.getBoolean("guided"))
      Assert.assertEquals("matched", report.getJSONObject("check").getString("result"))
      Assert.assertEquals("valid", report.getJSONObject("check").getString("reasoningStatus"))
      Assert.assertEquals(1, report.getJSONArray("attempts").length())
      if (!expectDisplay) Assert.assertFalse(power.isInteractive)
      if (capture) {
        val counts = states.last { it.phase == "live" }
        val evidence = JSONObject().put("report", report).put("questions", counts.questions)
          .put("answers", counts.answers).put("cues", counts.cues)
        File(context.getExternalFilesDir(null), "lesson-${model.name}.json").writeText(evidence.toString())
      }
      val count = packets.get()
      delay(300)
      Assert.assertEquals(count, packets.get())
      device.services.speech.simulateTranscription("Turn off $callName", isFinal = true, confidence = 1f)
      waitFor("hands-free listening off") { states.last().phase == "off" && !device.services.speech.isListening }
    } finally {
      context.stopService(service)
      if (!power.isInteractive) { shell("input keyevent KEYCODE_WAKEUP"); shell("wm dismiss-keyguard") }
      instrumentation.runOnMainSync { activity.finish() }
      monitor.cancelAndJoin()
      server.shutdown()
    }
  }

  @Test fun missingSpeakerNeverUsesPhone() = runBlocking {
    val output = GlassesSpeaker(context, "unavailable-output")
    try {
      val error = runCatching { output.say("Test") }.exceptionOrNull()
      Assert.assertTrue(error?.message?.contains("disconnected") == true)
    } finally { output.close() }
  }
}
