package ai.edulens.glasses

internal data class HistoryFrames(val frames: Int, val jankyFrames: Int)

private data class FrameSample(val pid: Int, val epoch: Long, val total: Long, val janky: Long)

private val processHeader = Regex("""\*\* Graphics info for pid ([1-9][0-9]*) \[ai\.edulens\.student] \*\*""")
private val frameCount = Regex("""[0-9]+""")
private val epochNanos = Regex("""([0-9]+)ns""")
// Android includes a rounded percentage and can display NaN for an empty counter.
private val jankyCount = Regex("""([0-9]+)(?:[ \t]+\((?:[0-9]+(?:\.[0-9]+)?|(?i:-?nan))%\))?""")

private fun frameSample(dump: String): FrameSample? {
  val lines = dump.lineSequence().map { it.trim() }.toList()
  val header = lines.singleOrNull { it.startsWith("** Graphics info for pid ") } ?: return null
  val pid = processHeader.matchEntire(header)?.groupValues?.get(1)?.toIntOrNull() ?: return null
  val body = lines.drop(lines.indexOf(header) + 1)
  fun value(field: String) = body.singleOrNull { it.startsWith("$field:") }?.substringAfter(':')?.trim()
  val epoch = epochNanos.matchEntire(value("Stats since").orEmpty())?.groupValues?.get(1)?.toLongOrNull() ?: return null
  val total = value("Total frames rendered")?.takeIf { frameCount.matches(it) }?.toLongOrNull() ?: return null
  val janky = jankyCount.matchEntire(value("Janky frames").orEmpty())?.groupValues?.get(1)?.toLongOrNull() ?: return null
  return if (epoch > 0 && janky <= total) FrameSample(pid, epoch, total, janky) else null
}

/** Android's global rendering counters must cover the same process and reset epoch. */
internal fun historyFrames(before: String, after: String): HistoryFrames? {
  val start = frameSample(before) ?: return null
  val end = frameSample(after) ?: return null
  if (end.pid != start.pid || end.epoch != start.epoch) return null
  val frames = end.total - start.total
  val janky = end.janky - start.janky
  if (frames !in 1L..Int.MAX_VALUE.toLong() || janky !in 0L..frames) return null
  return HistoryFrames(frames.toInt(), janky.toInt())
}
