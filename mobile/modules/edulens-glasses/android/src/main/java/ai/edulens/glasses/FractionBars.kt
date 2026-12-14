package ai.edulens.glasses

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import androidx.core.graphics.createBitmap

/** Both bars represent the same whole, and the shaded portion has exactly the same width. */
internal fun fractionBars(compare: Boolean): Bitmap {
  val bitmap = createBitmap(384, 110)
  val canvas = Canvas(bitmap)
  val paint = Paint(Paint.ANTI_ALIAS_FLAG)
  for ((row, parts) in (if (compare) listOf(2, 4) else listOf(2)).withIndex()) {
    val top = 5f + row * 55f
    paint.style = Paint.Style.FILL
    paint.color = Color.rgb(48, 57, 70)
    canvas.drawRect(4f, top, 380f, top + 40f, paint)
    paint.color = Color.WHITE
    canvas.drawRect(4f, top, 192f, top + 40f, paint)
    paint.style = Paint.Style.STROKE
    paint.strokeWidth = 2f
    canvas.drawRect(4f, top, 380f, top + 40f, paint)
    for (boundary in 1 until parts) {
      val x = 4f + 376f * boundary / parts
      paint.color = if (x <= 192f) Color.BLACK else Color.WHITE
      canvas.drawLine(x, top + 1f, x, top + 39f, paint)
    }
  }
  return bitmap
}
