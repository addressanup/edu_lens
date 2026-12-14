package ai.edulens.glasses

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.media.AudioRouting
import android.media.MediaPlayer
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import java.io.File
import java.io.FileInputStream
import java.util.Locale
import java.util.UUID
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.delay
import kotlinx.coroutines.withTimeout

internal interface LessonVoice : AutoCloseable {
  suspend fun prepare() {}
  suspend fun say(text: String)
  fun setSlow(slow: Boolean) {}
  override fun close() {}
}

internal fun glassesOutputs(context: Context): List<AudioDeviceInfo> =
  context.getSystemService(AudioManager::class.java).getDevices(AudioManager.GET_DEVICES_OUTPUTS).filter {
    it.address.isNotBlank() && (it.type == AudioDeviceInfo.TYPE_BLUETOOTH_A2DP ||
      (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && it.type == AudioDeviceInfo.TYPE_BLE_HEADSET))
  }.distinctBy { it.address }

/** Render locally, start playback muted, and allow sound only on the output selected in setup. */
internal class GlassesSpeaker(private val context: Context, private val address: String) : LessonVoice {
  private val initialized = CompletableDeferred<Int>()
  private val engine = TextToSpeech(context) { initialized.complete(it) }
  private val waiting = java.util.concurrent.ConcurrentHashMap<String, CompletableDeferred<Unit>>()
  private val cache = File(context.cacheDir, "edulens-voice")

  init {
    cache.mkdirs()
    cache.listFiles()?.forEach { it.delete() }
    engine.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
      override fun onStart(id: String) {}
      override fun onDone(id: String) { waiting.remove(id)?.complete(Unit) }
      @Deprecated("Android callback")
      override fun onError(id: String) { waiting.remove(id)?.completeExceptionally(IllegalStateException("Android could not synthesize speech.")) }
    })
  }

  override suspend fun prepare() {
    check(withTimeout(10000) { initialized.await() } == TextToSpeech.SUCCESS) { "Install an Android speech engine to hear the tutor." }
    val localVoice = engine.voices?.filter { it.locale.language == "en" && !it.isNetworkConnectionRequired }
      ?.sortedByDescending { it.locale == Locale.US }?.firstOrNull()
    check(localVoice != null && engine.setVoice(localVoice) == TextToSpeech.SUCCESS) { "Install an offline English voice in Android speech settings." }
    requireOutput()
  }

  private fun requireOutput() = checkNotNull(glassesOutputs(context).firstOrNull { it.address == address }) {
    "The selected glasses audio output disconnected."
  }

  override fun setSlow(slow: Boolean) { engine.setSpeechRate(if (slow) 0.75f else 1f) }

  override suspend fun say(text: String) {
    requireOutput()
    val id = UUID.randomUUID().toString()
    val file = File.createTempFile("hint-", ".wav", cache)
    val result = CompletableDeferred<Unit>()
    waiting[id] = result
    try {
      check(engine.synthesizeToFile(text, android.os.Bundle(), file, id) == TextToSpeech.SUCCESS)
      withTimeout(12000) { result.await() }
      val player = MediaPlayer()
      var listener: AudioRouting.OnRoutingChangedListener? = null
      var audible = false
      try {
        val ended = CompletableDeferred<Unit>()
        val target = requireOutput()
        player.setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
        FileInputStream(file).use { player.setDataSource(it.fd) }
        file.delete()
        player.prepare()
        check(player.setPreferredDevice(target)) { "Android could not select the glasses speakers." }
        player.setVolume(0f, 0f)
        fun onTarget() = player.routedDevice?.let { it.type == target.type && it.address == address } == true
        listener = AudioRouting.OnRoutingChangedListener {
          if (audible && !onTarget()) {
            player.setVolume(0f, 0f)
            ended.completeExceptionally(IllegalStateException("Glasses audio disconnected."))
          }
        }
        player.addOnRoutingChangedListener(listener, Handler(Looper.getMainLooper()))
        player.setOnCompletionListener { if (audible) ended.complete(Unit) }
        player.setOnErrorListener { _, _, _ ->
          ended.completeExceptionally(IllegalStateException("Android could not play the explanation.")); true
        }
        player.start()
        withTimeout(2500) { while (!onTarget()) delay(10) }
        val rewound = CompletableDeferred<Unit>()
        player.setOnSeekCompleteListener { rewound.complete(Unit) }
        player.seekTo(0, MediaPlayer.SEEK_CLOSEST)
        withTimeout(2000) { rewound.await() }
        if (!player.isPlaying) player.start()
        audible = true
        check(onTarget()) { "Glasses audio disconnected." }
        player.setVolume(1f, 1f)
        withTimeout(player.duration.toLong().coerceAtLeast(1000) + 3000) { ended.await() }
      } finally {
        audible = false
        listener?.let { player.removeOnRoutingChangedListener(it) }
        runCatching { player.setVolume(0f, 0f) }
        player.release()
      }
    } finally {
      waiting.remove(id)
      engine.stop()
      file.delete()
    }
  }

  override fun close() { engine.stop(); engine.shutdown() }
}
