package ai.edulens.glasses

import android.content.Context
import android.view.SurfaceView
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.LinearLayout
import android.widget.ScrollView
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat

/** Keep one camera surface and the same input field during rotation and window resizing. */
internal class PhoneStandLayout(context: Context) : LinearLayout(context) {
  val preview = SurfaceView(context).apply {
    contentDescription = context.getString(R.string.edulens_phone_preview)
  }
  val controls = LinearLayout(context).apply { orientation = VERTICAL }

  init {
    val gap = (12 * resources.displayMetrics.density).toInt()
    ViewCompat.setOnApplyWindowInsetsListener(this) { view, insets ->
      val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or
        WindowInsetsCompat.Type.displayCutout() or WindowInsetsCompat.Type.ime())
      view.setPadding(bars.left + gap, bars.top + gap, bars.right + gap, bars.bottom + gap)
      insets
    }
    orientation = VERTICAL
    addView(preview, LayoutParams(MATCH_PARENT, 0, 0.42f))
    val scroll = ScrollView(context).apply {
      isFillViewport = true
      addView(controls, MATCH_PARENT, WRAP_CONTENT)
    }
    addView(scroll, LayoutParams(MATCH_PARENT, 0, 0.58f))
  }

  override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
    val width = MeasureSpec.getSize(widthMeasureSpec) - paddingLeft - paddingRight
    val height = MeasureSpec.getSize(heightMeasureSpec) - paddingTop - paddingBottom
    val mode = if (width > height && width >= 500 * resources.displayMetrics.density) HORIZONTAL else VERTICAL
    if (mode != orientation) {
      orientation = mode
      for (i in 0 until childCount) {
        val params = getChildAt(i).layoutParams
        params.width = if (mode == HORIZONTAL) 0 else MATCH_PARENT
        params.height = if (mode == VERTICAL) 0 else MATCH_PARENT
      }
    }
    super.onMeasure(widthMeasureSpec, heightMeasureSpec)
  }
}
