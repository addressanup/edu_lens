package ai.edulens.glasses

/** State of one issued reply on the main thread, with totals for this lesson. */
internal class ReplyDelivery {
  private enum class State { RECEIVING, COMPLETE, CANCELED }

  private var turn = 0
  private var state = State.CANCELED
  private var playing = false
  private var lastHeard = 0
  var displayed = 0
    private set
  var heard = 0
    private set

  fun begin(id: Int) {
    require(id > turn)
    turn = id
    state = State.RECEIVING
    playing = false
  }

  fun receiving(id: Int) = id == turn && state == State.RECEIVING

  fun complete(id: Int, shown: Boolean = false): Boolean {
    if (!receiving(id)) return false
    state = State.COMPLETE
    if (shown) displayed++
    return true
  }

  fun playbackStarted(id: Int) {
    if (id == turn && state != State.CANCELED) playing = true
  }

  fun playbackStopped() { playing = false }

  fun playbackFinished(id: Int): Boolean {
    if (id != turn || state != State.COMPLETE || !playing || id == lastHeard) return false
    playing = false
    lastHeard = id
    heard++
    return true
  }

  fun cancel() {
    state = State.CANCELED
    playing = false
  }
}
