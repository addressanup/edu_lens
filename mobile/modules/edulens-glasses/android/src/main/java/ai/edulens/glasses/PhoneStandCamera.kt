package ai.edulens.glasses

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.ImageFormat
import android.hardware.camera2.*
import android.media.ImageReader
import android.os.Handler
import android.os.Looper
import java.nio.ByteBuffer

/** One rear-camera JPEG per second while the stand activity is visible. */
internal class PhoneStandCamera(context: Context, val frame: (ByteBuffer) -> Unit, val failed: () -> Unit) : AutoCloseable {
  private val manager = context.getSystemService(CameraManager::class.java)
  private val handler = Handler(Looper.getMainLooper())
  private var device: CameraDevice? = null
  private var session: CameraCaptureSession? = null
  private var reader: ImageReader? = null
  private var closed = false

  @SuppressLint("MissingPermission")
  fun open() {
    val id = manager.cameraIdList.first { manager.getCameraCharacteristics(it)
      .get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_BACK }
    val info = manager.getCameraCharacteristics(id)
    val sizes = requireNotNull(info.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP))
    val size = sizes.getOutputSizes(ImageFormat.JPEG).filter { it.width * it.height <= 1280 * 960 }.maxBy { it.width * it.height }
    val output = ImageReader.newInstance(size.width, size.height, ImageFormat.JPEG, 2)
    reader = output
    output.setOnImageAvailableListener({ images ->
      if (!closed) try {
        images.acquireLatestImage()?.use { frame(it.planes[0].buffer) }
      } catch (_: Exception) { failed() }
    }, handler)
    manager.openCamera(id, object : CameraDevice.StateCallback() {
      override fun onOpened(camera: CameraDevice) {
        if (closed) { camera.close(); return }
        device = camera
        try {
          camera.createCaptureSession(listOf(output.surface), object : CameraCaptureSession.StateCallback() {
            override fun onConfigured(capture: CameraCaptureSession) {
              if (closed) { capture.close(); return }
              session = capture
              val snap = object : Runnable {
                override fun run() {
                  if (closed) return
                  try {
                    val shot = camera.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE).apply {
                      addTarget(output.surface)
                      set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE)
                      set(CaptureRequest.JPEG_ORIENTATION, info.get(CameraCharacteristics.SENSOR_ORIENTATION))
                      set(CaptureRequest.JPEG_QUALITY, 75.toByte())
                    }
                    capture.capture(shot.build(), null, handler)
                    handler.postDelayed(this, 1000)
                  } catch (_: Exception) { failed() }
                }
              }
              snap.run()
            }
            override fun onConfigureFailed(capture: CameraCaptureSession) { if (!closed) failed() }
          }, handler)
        } catch (_: Exception) { failed() }
      }
      override fun onDisconnected(camera: CameraDevice) { camera.close(); if (!closed) failed() }
      override fun onError(camera: CameraDevice, code: Int) { camera.close(); if (!closed) failed() }
    }, handler)
  }

  override fun close() {
    closed = true
    handler.removeCallbacksAndMessages(null)
    session?.close()
    device?.close()
    reader?.close()
  }
}
