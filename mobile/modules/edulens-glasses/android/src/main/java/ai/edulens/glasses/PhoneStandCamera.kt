package ai.edulens.glasses

import android.annotation.SuppressLint
import android.graphics.ImageFormat
import android.hardware.camera2.*
import android.hardware.camera2.params.OutputConfiguration
import android.hardware.camera2.params.SessionConfiguration
import android.media.ImageReader
import android.os.Handler
import android.os.Looper
import android.view.Surface
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.View
import java.nio.ByteBuffer
import kotlin.math.abs

/** Continuous local viewfinder and one rear-camera JPEG per second for the lesson. */
internal class PhoneStandCamera(
  private val preview: SurfaceView,
  private val frame: (ByteBuffer) -> Unit,
  private val failed: () -> Unit
) : SurfaceHolder.Callback, AutoCloseable {
  private val manager = preview.context.getSystemService(CameraManager::class.java)
  private val handler = Handler(Looper.getMainLooper())
  private val id = manager.cameraIdList.first { manager.getCameraCharacteristics(it)
    .get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_BACK }
  private val info = manager.getCameraCharacteristics(id)
  private val sizes = requireNotNull(info.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP))
  private val jpegSize = sizes.getOutputSizes(ImageFormat.JPEG).filter { it.width * it.height <= 1280 * 960 }
    .maxBy { it.width * it.height }
  private val previewSize = sizes.getOutputSizes(SurfaceHolder::class.java)
    .filter { it.width <= 1920 && it.height <= 1080 }
    .minWith(compareBy({ abs(it.width.toDouble() / it.height - jpegSize.width.toDouble() / jpegSize.height) },
      { abs(it.width - jpegSize.width) }))
  private val sensorOrientation = info.get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 0
  private val continuousFocus = info.get(CameraCharacteristics.CONTROL_AF_AVAILABLE_MODES)
    ?.contains(CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE) == true
  private val layoutListener = View.OnLayoutChangeListener { _, _, _, _, _, _, _, _, _ -> fitPreview() }
  private var device: CameraDevice? = null
  private var session: CameraCaptureSession? = null
  private var reader: ImageReader? = null
  private var snapshot: Runnable? = null
  private var attached = false

  fun open() {
    if (attached) return
    attached = true
    preview.addOnLayoutChangeListener(layoutListener)
    fitPreview()
    val holder = preview.holder
    holder.addCallback(this)
    holder.setFixedSize(previewSize.width, previewSize.height)
    // The tutor may connect after Android has already created and sized the surface.
    if (holder.surface.isValid) startIfSized(holder, holder.surfaceFrame.width(), holder.surfaceFrame.height())
  }

  private fun relativeRotation() = (sensorOrientation - (preview.display?.rotation ?: 0) * 90 + 360) % 360

  private fun fitPreview() {
    if (preview.width == 0 || preview.height == 0) return
    val sideways = relativeRotation() % 180 != 0
    val width = if (sideways) previewSize.height else previewSize.width
    val height = if (sideways) previewSize.width else previewSize.height
    val scale = minOf(preview.width.toFloat() / width, preview.height.toFloat() / height)
    preview.scaleX = width * scale / preview.width
    preview.scaleY = height * scale / preview.height
  }

  override fun surfaceCreated(holder: SurfaceHolder) {}

  override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {
    startIfSized(holder, width, height)
  }

  private fun startIfSized(holder: SurfaceHolder, width: Int, height: Int) {
    if (!attached || !holder.surface.isValid || reader != null || width != previewSize.width || height != previewSize.height) return
    try { start(holder) } catch (_: Exception) { failed() }
  }

  @SuppressLint("MissingPermission")
  private fun start(holder: SurfaceHolder) {
    val output = ImageReader.newInstance(jpegSize.width, jpegSize.height, ImageFormat.JPEG, 2)
    reader = output
    output.setOnImageAvailableListener({ images ->
      if (reader === images) try {
        images.acquireLatestImage()?.use { frame(it.planes[0].buffer) }
      } catch (_: Exception) { failed() }
    }, handler)
    manager.openCamera(id, object : CameraDevice.StateCallback() {
      override fun onOpened(camera: CameraDevice) {
        if (reader !== output) { camera.close(); return }
        device = camera
        try {
          val outputs = listOf(OutputConfiguration(holder.surface), OutputConfiguration(output.surface))
          val callback = object : CameraCaptureSession.StateCallback() {
            override fun onConfigured(capture: CameraCaptureSession) {
              if (reader !== output) { capture.close(); return }
              session = capture
              try {
                startRequests(camera, capture, holder.surface, output.surface)
              } catch (_: Exception) { failed() }
            }
            override fun onConfigureFailed(capture: CameraCaptureSession) {
              capture.close()
              if (reader === output) failed()
            }
          }
          camera.createCaptureSession(SessionConfiguration(SessionConfiguration.SESSION_REGULAR, outputs,
            preview.context.mainExecutor, callback))
        } catch (_: Exception) { failed() }
      }
      override fun onDisconnected(camera: CameraDevice) { camera.close(); if (reader === output) failed() }
      override fun onError(camera: CameraDevice, code: Int) { camera.close(); if (reader === output) failed() }
    }, handler)
  }

  private fun startRequests(camera: CameraDevice, capture: CameraCaptureSession, viewfinder: Surface, jpeg: Surface) {
    val previewRequest = camera.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply {
      addTarget(viewfinder)
      if (continuousFocus) set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE)
    }.build()
    capture.setRepeatingRequest(previewRequest, null, handler)
    val shot = camera.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE).apply {
      addTarget(viewfinder)
      addTarget(jpeg)
      if (continuousFocus) set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE)
      set(CaptureRequest.JPEG_QUALITY, 75.toByte())
    }
    val snap = object : Runnable {
      override fun run() {
        if (session !== capture) return
        try {
          // The surface can stay alive through a rotation, including a 180 degree turn.
          shot.set(CaptureRequest.JPEG_ORIENTATION, relativeRotation())
          capture.capture(shot.build(), null, handler)
          handler.postDelayed(this, 1000)
        } catch (_: Exception) { failed() }
      }
    }
    snapshot = snap
    snap.run()
  }

  override fun surfaceDestroyed(holder: SurfaceHolder) = stopCapture()

  private fun stopCapture() {
    snapshot?.let(handler::removeCallbacks)
    snapshot = null
    session?.close()
    session = null
    device?.close()
    device = null
    reader?.close()
    reader = null
  }

  override fun close() {
    attached = false
    preview.holder.removeCallback(this)
    preview.removeOnLayoutChangeListener(layoutListener)
    stopCapture()
  }
}
