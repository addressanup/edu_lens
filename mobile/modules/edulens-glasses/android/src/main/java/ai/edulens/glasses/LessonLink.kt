package ai.edulens.glasses

import java.io.IOException
import java.nio.ByteBuffer
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.channels.Channel
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString.Companion.toByteString
import org.json.JSONObject

/** The server receives the live HEVC stream only between spoken start and end commands. */
internal class LessonLink(endpoint: String, visuals: Boolean, lastAttempts: org.json.JSONArray, stage: String?, goal: String?, private val scores: LessonScores, source: String = "glasses") : AutoCloseable {
  companion object {
    private val client = OkHttpClient.Builder().pingInterval(15, TimeUnit.SECONDS).retryOnConnectionFailure(false).build()
  }
  val events = Channel<JSONObject>(16)
  private val socket = client.newWebSocket(Request.Builder().url(endpoint).build(), object : WebSocketListener() {
    override fun onOpen(webSocket: WebSocket, response: Response) {
      val start = JSONObject().put("type", "start").put("visuals", visuals).put("lesson", "fractions").put("scoreVersion", 2)
        .put("lastAttempts", lastAttempts).put("source", source).put("stage", stage).put("goal", goal)
      if (source == "phone_stand") start.put("reportTutorMode", true).put("reportEarlierPractice", true)
      webSocket.send(start.toString())
    }
    override fun onMessage(webSocket: WebSocket, text: String) {
      val event = runCatching { if (text.length <= 5000) JSONObject(text) else null }.getOrNull()
      if (event != null) scores.accept(event)
      if (event == null || events.trySend(event).isFailure) {
        events.close(IOException("The tutor connection could not keep up."))
        webSocket.cancel()
      }
    }
    override fun onClosed(webSocket: WebSocket, code: Int, reason: String) { events.close() }
    override fun onClosing(webSocket: WebSocket, code: Int, reason: String) { webSocket.close(code, null); events.close() }
    override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
      events.close(IOException("The tutor connection was lost. Check the connection to the tutor server."))
    }
  })

  fun frame(buffer: ByteBuffer) {
    check(buffer.remaining() in 1..524288 && socket.queueSize() < 1048576) { "The video connection could not keep up." }
    check(socket.send(buffer.duplicate().toByteString())) { "The video connection closed." }
  }
  fun ask(id: Int, question: String) {
    scores.expect(id)
    check(socket.send(JSONObject().put("type", "ask").put("id", id).put("text", question).toString()))
  }
  fun cancelTurn() { socket.send("""{"type":"cancel"}""") }
  fun heard(id: Int) { socket.send(JSONObject().put("type", "heard").put("id", id).toString()) }
  override fun close() {
    scores.close()
    if (socket.queueSize() == 0L && socket.send("""{"type":"end"}""")) socket.close(1000, null)
    else socket.cancel()
    events.cancel()
  }
}
