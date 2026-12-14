package ai.edulens.glasses

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class LessonScoreContractTest {
  @Test fun sharedServerAndAndroidScoreTraces() = runBlocking {
    val assets = InstrumentationRegistry.getInstrumentation().context.assets
    val contract = assets.open("score_events_v1.json").bufferedReader().use { JSONObject(it.readText()) }
    assertEquals(1, contract.getInt("version"))
    val traces = contract.getJSONArray("traces")
    for (index in 0 until traces.length()) {
      val trace = traces.getJSONObject(index)
      try {
        withTimeout(10_000) { replay(contract, trace) }
      } catch (error: Exception) {
        throw AssertionError(trace.getString("name"), error)
      }
    }
  }

  private suspend fun replay(contract: JSONObject, trace: JSONObject) {
    val name = trace.getString("name")
    val source = trace.optString("source", "glasses")
    val controls = Channel<JSONObject>(Channel.UNLIMITED)
    val connected = CompletableDeferred<WebSocket>()
    val scores = LessonScores()
    MockWebServer().use { server ->
      server.enqueue(MockResponse.Builder().webSocketUpgrade(object : WebSocketListener() {
        override fun onMessage(webSocket: WebSocket, text: String) {
          val control = JSONObject(text)
          controls.trySend(control)
          if (control.getString("type") == "start") {
            connected.complete(webSocket)
            webSocket.send("""{"type":"ready"}""")
          }
        }

        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
          webSocket.close(code, null)
        }
      }).build())
      server.start()
      val endpoint = server.url("/api/v1/glasses/live").toString().replaceFirst("http:", "ws:")
      val history = trace.optJSONArray("lastAttempts") ?: JSONArray()
      val link = LessonLink(endpoint, false, history, null, null, scores, source)
      var ended = false
      try {
        val peer = connected.await()
        val start = controls.receive()
        assertEquals(name, source, start.getString("source"))
        assertEquals(name, source == "phone_stand", start.opt("reportTutorMode") == true)
        assertEquals(name, source == "phone_stand", start.opt("reportEarlierPractice") == true)
        assertEquals(name, 2, start.getInt("scoreVersion"))
        assertEquals(name, history.toString(), start.getJSONArray("lastAttempts").toString())
        assertEquals(name, "ready", link.events.receive().getString("type"))
        val closed = CompletableDeferred<Unit>()
        link.events.invokeOnClose { closed.complete(Unit) }
        val events = contract.getJSONObject("events")
        val steps = trace.getJSONArray("steps")
        for (index in 0 until steps.length()) {
          val step = steps.getJSONArray(index)
          val operation = step.getString(0)
          val label = "$name, step $index ($operation)"
          when (operation) {
            "ask" -> {
              val turn = step.getInt(1)
              val question = contract.getJSONObject("questions").getString(turn.toString())
              link.ask(turn, question)
              val control = controls.receive()
              assertEquals(label, "ask", control.getString("type"))
              assertEquals(label, turn, control.getInt("id"))
              assertEquals(label, question, control.getString("text"))
            }
            "cancel" -> {
              link.cancelTurn()
              assertEquals(label, "cancel", controls.receive().getString("type"))
            }
            "deliver", "repeat", "inject" -> {
              val packets = if (operation == "inject") contract.getJSONObject("injected") else events
              val packet = packets.getJSONObject(step.getString(1))
              assertTrue(label, peer.send(packet.toString()))
              assertEquals(label, packet.getString("type"), link.events.receive().getString("type"))
            }
            "hold" -> Unit // Withhold this packet from Android until an explicit repeat.
            "disconnect" -> {
              assertTrue(label, peer.send(events.getJSONObject(step.getString(1)).toString()))
              assertTrue(label, peer.close(1000, null))
              closed.await() // Do not consume the score through the UI event queue.
            }
            "end" -> {
              link.close()
              ended = true
              assertEquals(label, "end", controls.receive().getString("type"))
            }
            "expect" -> {
              val expected = contract.getJSONObject("states").getJSONObject(step.getString(1))
              val attempts = expected.getJSONArray("attempts")
              val expectedFields = (0 until attempts.length()).map { fields(attempts.getJSONObject(it)) }
              assertEquals(label, expectedFields, scores.snapshot().map { fields(it.json()) })
              assertEquals(label, expected.opt("topic") as? String, scores.topic)
            }
            else -> error("Unknown operation $label")
          }
        }
      } finally {
        if (!ended) link.close()
      }
    }
  }

  private fun fields(check: JSONObject) = check.keys().asSequence().associateWith { check.get(it) }
}
