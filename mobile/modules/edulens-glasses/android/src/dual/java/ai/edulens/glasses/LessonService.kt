package ai.edulens.glasses

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioDeviceCallback
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import androidx.core.app.NotificationCompat
import com.meta.wearable.dat.core.selectors.SpecificDeviceSelector
import com.meta.wearable.dat.core.types.DeviceIdentifier
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow

internal open class LessonService : Service() {
  companion object {
    internal val current = MutableStateFlow(LessonStatus("off"))
    internal var issue = ""
    private const val ACTIVE_WAKE_MS = 30 * 60_000L
    private const val STANDBY_MS = 5 * 60_000L
    private const val CHANNEL = "glasses-lesson"
    internal fun enable(context: Context) { context.startForegroundService(Intent(context, LessonService::class.java)) }
    internal fun disable(context: Context) { context.stopService(Intent(context, LessonService::class.java)) }
  }
  private val scope = CoroutineScope(Dispatchers.Main.immediate + SupervisorJob())
  private var running: Job? = null
  private var standby: Job? = null
  protected open val standbyTimeoutMs: Long = STANDBY_MS
  private var wake: PowerManager.WakeLock? = null
  private var address = ""
  private lateinit var tutorName: TutorCallName
  protected open fun speakerFor(address: String): LessonVoice = GlassesSpeaker(this, address)
  protected open val lessonEndpoint = "ws://127.0.0.1:8000/api/v1/glasses/live"
  private val routes = object : AudioDeviceCallback() {
    override fun onAudioDevicesRemoved(removed: Array<AudioDeviceInfo>) {
      if (removed.any { it.address == address } && glassesOutputs(this@LessonService).none { it.address == address }) {
        issue = "Glasses audio disconnected. Reconnect your glasses and enable hands-free mode."
        stopSelf()
      }
    }
  }
  override fun onBind(intent: Intent?): IBinder? = null

  override fun onCreate() {
    super.onCreate()
    tutorName = TutorCallName.saved(settings(this))
    getSystemService(NotificationManager::class.java).createNotificationChannel(NotificationChannel(CHANNEL, "Glasses tutoring", NotificationManager.IMPORTANCE_LOW))
  }

  private fun notification(phase: String): android.app.Notification {
    val stop = PendingIntent.getService(this, 1, Intent(this, javaClass).setAction("disable"),
      PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
    val open = packageManager.getLaunchIntentForPackage(packageName)?.let {
      PendingIntent.getActivity(this, 0, it, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
    }
    val description = when (phase) {
      "live" -> "Lesson live · glasses camera and voice active"
      "paused" -> "Lesson paused · camera off · say “end lesson” to finish"
      "armed" -> "Say “${tutorName.value}” and your question · standby ends after 5 minutes"
      else -> "Connecting to your glasses"
    }
    return NotificationCompat.Builder(this, CHANNEL).setSmallIcon(android.R.drawable.ic_btn_speak_now)
      .setContentTitle("EduLens hands-free").setContentText(description).setContentIntent(open)
      .setOngoing(true).setOnlyAlertOnce(true).addAction(0, "Disable", stop).build()
  }

  private fun onLessonStatus(status: LessonStatus) {
    val oldPhase = current.value.phase
    current.value = status
    if (status.phase != "armed") wake?.acquire(ACTIVE_WAKE_MS)
    if (oldPhase == status.phase) return
    standby?.cancel()
    if (status.phase == "armed") {
      wake?.acquire(standbyTimeoutMs + 10_000L)
      standby = scope.launch {
        delay(standbyTimeoutMs)
        issue = "Hands-free standby ended after inactivity. Enable hands-free mode to listen again."
        stopSelf()
      }
    }
    getSystemService(NotificationManager::class.java).notify(1731, notification(status.phase))
  }

  override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
    startForeground(1731, notification(current.value.phase), ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
    if (intent?.action == "disable") { stopSelf(); return START_NOT_STICKY }
    if (running != null) return START_NOT_STICKY
    current.value = LessonStatus("connecting")
    issue = ""
    val prefs = settings(this)
    address = prefs.getString("output", "").orEmpty()
    getSystemService(AudioManager::class.java).registerAudioDeviceCallback(routes, Handler(Looper.getMainLooper()))
    running = scope.launch {
      val speaker = speakerFor(address)
      try {
        speaker.prepare()
        val selected = checkNotNull(prefs.getString("device", null)) { "Choose the glasses and their audio output in setup." }
        val device = checkNotNull(SpecificDeviceSelector(DeviceIdentifier(selected)).activeDevice()) { "Wear your paired glasses and open the arms." }
        wake = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "EduLens:Glasses").apply {
          setReferenceCounted(false)
          acquire(60_000L)
        }
        val record = LearningRecord.selected(this@LessonService)
        val profile = record?.let { LearningRecord.profile(it) }
        val support = profile?.optString("support")
        speaker.setSlow(support == "Slower speech")
        WearableLesson(device, tutorName, prefs.getBoolean("visuals", true) && support != "Spoken only", speaker, ::onLessonStatus, { report ->
          if (record == null) report.save(prefs) else {
            LearningRecord.save(record, report)
            LearningRecord.syncPending(applicationContext)
          }
        }, lessonEndpoint, practiceCatalog(this@LessonService).keys().asSequence().toSet(), {
          priorAttempts(this@LessonService, record)
        }, profile?.optString("stage"), profile?.optString("goal"), support == "Slower speech").run()
      } catch (e: TimeoutCancellationException) {
        issue = "Glasses or audio setup timed out. Check the glasses and their permissions."
      } catch (e: CancellationException) { throw e }
      catch (e: Exception) { issue = e.message ?: "The glasses disconnected." }
      finally {
        standby?.cancel()
        speaker.close()
        if (wake?.isHeld == true) wake?.release()
        current.value = LessonStatus("off")
        stopSelf()
      }
    }
    return START_NOT_STICKY
  }

  override fun onDestroy() {
    getSystemService(AudioManager::class.java).unregisterAudioDeviceCallback(routes)
    scope.cancel()
    stopForeground(STOP_FOREGROUND_REMOVE)
    super.onDestroy()
  }
}
