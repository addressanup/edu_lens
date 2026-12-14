package ai.edulens.glasses

import org.json.JSONObject

/** Score receipt runs on the socket thread. Playback and report finalization run on the main thread. */
internal class LessonScores(private val practiceTopics: Set<String>? = null) {
  private val recorded = mutableListOf<FractionCheck>()
  private val issued = mutableSetOf<Int>()
  private var closed = false
  private var paused = false
  private var lastIssued = 0
  private var topicTurn = 0
  @Volatile var topic: String? = null
    private set

  @Synchronized fun snapshot(): List<FractionCheck> = recorded.toList()
  @Synchronized fun expect(turn: Int) {
    if (!closed && !paused && turn > lastIssued) {
      issued.add(turn)
      lastIssued = turn
    }
  }
  @Synchronized fun close() { closed = true; issued.clear() }

  @Synchronized fun practice(turn: Int, value: String?) {
    if (!closed && turn >= topicTurn && !value.isNullOrEmpty() && (practiceTopics == null || value in practiceTopics)) {
      topic = value
      topicTurn = turn
    }
  }

  /** Accept the first score for an issued turn, even when its reply never reaches the screen or speakers. */
  @Synchronized fun accept(event: JSONObject): Boolean {
    val turn = event.opt("id") as? Int ?: return false
    if (closed || turn !in issued) return false
    val kind = event.optString("type")
    // A local pause covers this turn and later ones. An earlier issued score
    // can still be in flight when the learner interrupts its playback.
    if (event.optBoolean("paused") && (kind == "say" || kind == "done")) {
      paused = true
      issued.removeAll { it >= turn }
      return false
    }
    // Completion without a score and notices also end eligibility. A canceled
    // turn, in contrast, can still deliver a score before its terminal packet.
    if (kind == "done" || kind == "notice") issued.remove(turn)
    if (kind != "say" && kind != "done") return false
    val data = event.optJSONObject("check") ?: return false
    if (data.opt("item") !is Int) return false
    val check = FractionCheck.read(data) ?: return false
    if (check.result == "asked" || recorded.lastOrNull()?.item != check.item) {
      recorded.add(check)
    } else {
      recorded[recorded.lastIndex] = check
    }
    issued.removeAll { it <= turn }
    practice(turn, event.opt("practice") as? String)
    return true
  }
}
