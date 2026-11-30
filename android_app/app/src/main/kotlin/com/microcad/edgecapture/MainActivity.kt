package com.microcad.edgecapture

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.ImageFormat
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.media.ImageReader
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.view.KeyEvent
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import com.microcad.edgecapture.hal.HalCapabilities
import com.microcad.edgecapture.hal.HardwareHalManager
import com.microcad.edgecapture.logging.SessionLogger
import com.microcad.edgecapture.net.UsbControlClient
import com.microcad.edgecapture.net.WifiStreamClient
import com.microcad.edgecapture.vision.EdgeYPlaneProcessor
import org.json.JSONObject
import java.io.ByteArrayOutputStream

class MainActivity : ComponentActivity() {

    private lateinit var hal: HardwareHalManager
    private lateinit var logger: SessionLogger
    private lateinit var wifiClient: WifiStreamClient
    private lateinit var controlClient: UsbControlClient
    private var caps: HalCapabilities? = null
    private var hostIp = "127.0.0.1"
    private var activeCamId: String? = null

    @Volatile private var exposureEv = 0
    @Volatile private var manualEdgeThresh = -1
    @Volatile private var autoFocusEnabled = true
    @Volatile private var focusDist = 0f
    @Volatile private var flashEnabled = false
    @Volatile private var zoomFactor = 1.0f

    private var cameraDevice: CameraDevice? = null
    private var captureSession: CameraCaptureSession? = null
    private var yuvReader: ImageReader? = null
    private var jpegReader: ImageReader? = null
    private var bgThread: HandlerThread? = null
    private var bgHandler: Handler? = null

    private var edgeBitmap by mutableStateOf<Bitmap?>(null)
    private var statusText by mutableStateOf("Initializing HAL...")
    private var isRecording by mutableStateOf(false)
    private var isCalibrating by mutableStateOf(false)
    private var isStreaming by mutableStateOf(false)
    private var fpsValue by mutableStateOf(0f)
    private var keyframeCount by mutableStateOf(0)

    private var frameCounter = 0
    private var fpsWindowStart = System.nanoTime()

    private val permLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) openBackCamera() else statusText = "Camera permission denied"
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        hal = HardwareHalManager(this)
        logger = SessionLogger(this)
        hostIp = intent?.getStringExtra("host_ip") ?: hostIp
        wifiClient = WifiStreamClient(hostIp, 5005)
        controlClient = UsbControlClient(hostIp, 5006)
        if (intent?.getBooleanExtra("autostream", false) == true) {
            isStreaming = true
            wifiClient.start(hostIp)
        }
        controlClient.start(hostIp) { cmd -> handleControlCommand(cmd) }

        hal.onImuSample = { nanos, a, g, m ->
            if (isRecording) logger.logImu(nanos, a, g, m)
        }
        hal.onProximityNear = {
            if (isRecording) triggerKeyframe("PROXIMITY")
        }

        setContent {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(Color.Black),
            ) {
                edgeBitmap?.let { bmp ->
                    Image(
                        bitmap = bmp.asImageBitmap(),
                        contentDescription = "AMOLED Edge Viewfinder",
                        modifier = Modifier.fillMaxSize(),
                        contentScale = ContentScale.Fit,
                    )
                }

                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .align(Alignment.TopStart)
                        .padding(12.dp),
                ) {
                    Text(
                        text = "EdgeCAD v2.0 | ${"%.1f".format(fpsValue)} FPS | Lux=${hal.lastLux.toInt()} | KF=$keyframeCount",
                        color = Color.White,
                        fontSize = 13.sp,
                    )
                    Text(
                        text = statusText,
                        color = Color.LightGray,
                        fontSize = 11.sp,
                    )
                }

                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .align(Alignment.BottomCenter)
                        .padding(12.dp),
                    horizontalArrangement = Arrangement.SpaceEvenly,
                ) {
                    val btnColors = ButtonDefaults.buttonColors(
                        containerColor = Color(0xFF1A1A1A),
                        contentColor = Color.White,
                    )
                    Button(
                        colors = btnColors,
                        onClick = {
                            if (!isCalibrating) {
                                hal.beginHardIronCalibration()
                                isCalibrating = true
                                statusText = "Rotate phone in Figure-8 (3D Hard-Iron)..."
                            } else {
                                val off = hal.finishHardIronCalibration()
                                isCalibrating = false
                                statusText = "Mag Offset=(${off[0].toInt()}, ${off[1].toInt()}, ${off[2].toInt()})"
                            }
                        },
                    ) {
                        Text(if (isCalibrating) "Done Mag" else "Cal Mag")
                    }

                    Button(
                        colors = btnColors,
                        onClick = {
                            if (!isRecording) {
                                val c = caps ?: return@Button
                                val dir = logger.startSession(c, hal.magOffset)
                                isRecording = true
                                keyframeCount = 0
                                statusText = "Logging -> ${dir.name}"
                            } else {
                                isRecording = false
                                logger.stopSession()
                                statusText = "Session saved ($keyframeCount keyframes)"
                            }
                        },
                    ) {
                        Text(if (isRecording) "Stop Scan" else "Start Scan")
                    }

                    Button(
                        colors = btnColors,
                        onClick = { if (isRecording) triggerKeyframe("TAP") },
                    ) {
                        Text("Keyframe")
                    }

                    Button(
                        colors = btnColors,
                        onClick = {
                            if (!isStreaming) {
                                isStreaming = true
                                wifiClient.start(hostIp)
                                statusText = "USB Stream -> $hostIp:5005"
                            } else {
                                isStreaming = false
                                wifiClient.stop()
                                statusText = "Stream stopped"
                            }
                        },
                    ) {
                        Text(if (isStreaming) "USB ON" else "USB")
                    }
                }
            }
        }
    }

    override fun onResume() {
        super.onResume()
        bgThread = HandlerThread("EdgeCamBg").apply { start() }
        bgHandler = Handler(bgThread!!.looper)
        hal.startSensors()
        controlClient.start(hostIp) { cmd -> handleControlCommand(cmd) }
        if (intent?.getBooleanExtra("autostream", false) == true) {
            isStreaming = true
            wifiClient.start(hostIp)
        }

        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) ==
            PackageManager.PERMISSION_GRANTED
        ) {
            openBackCamera()
        } else {
            permLauncher.launch(Manifest.permission.CAMERA)
        }
    }

    override fun onPause() {
        if (isRecording) {
            isRecording = false
            logger.stopSession()
        }
        wifiClient.stop()
        controlClient.stop()
        isStreaming = false
        hal.stopSensors()
        captureSession?.close(); captureSession = null
        cameraDevice?.close(); cameraDevice = null
        yuvReader?.close(); yuvReader = null
        jpegReader?.close(); jpegReader = null
        bgThread?.quitSafely(); bgThread = null
        super.onPause()
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent?): Boolean {
        if (keyCode == KeyEvent.KEYCODE_VOLUME_DOWN && isRecording) {
            triggerKeyframe("VOL_KEY")
            return true
        }
        return super.onKeyDown(keyCode, event)
    }

    @SuppressLint("MissingPermission")
    private fun openBackCamera(requestedCamId: String? = null) {
        val cm = getSystemService(Context.CAMERA_SERVICE) as CameraManager
        val camId = if (requestedCamId != null && cm.cameraIdList.contains(requestedCamId)) {
            requestedCamId
        } else {
            cm.cameraIdList.firstOrNull { id ->
                cm.getCameraCharacteristics(id).get(CameraCharacteristics.LENS_FACING) ==
                    CameraCharacteristics.LENS_FACING_BACK
            } ?: cm.cameraIdList.firstOrNull() ?: return
        }
        activeCamId = camId

        val probed = hal.probeCapabilities(camId)
        caps = probed
        statusText = "HAL: RAM=${probed.ramMb}MB (${probed.ramTier}) | Gyro=${probed.hasGyro} | VIO=${probed.vioFallbackActive}"

        val w = 640
        val h = 480
        val outPixels = IntArray(w * h)
        val bmpA = Bitmap.createBitmap(h, w, Bitmap.Config.ARGB_8888)
        val bmpB = Bitmap.createBitmap(h, w, Bitmap.Config.ARGB_8888)
        var useA = true

        yuvReader = ImageReader.newInstance(w, h, ImageFormat.YUV_420_888, 2).apply {
            setOnImageAvailableListener({ reader ->
                val img = reader.acquireLatestImage() ?: return@setOnImageAvailableListener
                val yPlane = img.planes[0]
                val targetBmp = if (useA) bmpA else bmpB
                useA = !useA
                EdgeYPlaneProcessor.renderYPlaneEdges(
                    yBuffer = yPlane.buffer,
                    rowStride = yPlane.rowStride,
                    width = img.width,
                    height = img.height,
                    lux = hal.lastLux,
                    outPixels = outPixels,
                    outBitmap = targetBmp,
                    manualThreshold = manualEdgeThresh,
                )
                if (isStreaming) {
                    val rgbJpeg = EdgeYPlaneProcessor.yuvImageToJpeg(img, quality = 60)
                    val edgeOut = ByteArrayOutputStream()
                    targetBmp.compress(Bitmap.CompressFormat.JPEG, 70, edgeOut)
                    val meta = JSONObject().apply {
                        put("fps", fpsValue)
                        put("lux", hal.lastLux)
                        put("ax", hal.lastAccel[0])
                        put("ay", hal.lastAccel[1])
                        put("az", hal.lastAccel[2])
                        put("gx", hal.lastGyro[0])
                        put("gy", hal.lastGyro[1])
                        put("gz", hal.lastGyro[2])
                        put("rot_deg", computeSensorRotationDeg(hal.lastAccel))
                    }.toString()
                    wifiClient.offerFrame(meta, rgbJpeg, edgeOut.toByteArray())
                }
                img.close()

                frameCounter += 1
                val now = System.nanoTime()
                val dtSec = (now - fpsWindowStart) / 1e9f
                if (dtSec >= 0.5f) {
                    fpsValue = frameCounter / dtSec
                    frameCounter = 0
                    fpsWindowStart = now
                    if (isRecording) logger.logContext(hal.lastLux, "STREAM", fpsValue)
                }
                runOnUiThread { edgeBitmap = targetBmp }
            }, bgHandler)
        }

        jpegReader = ImageReader.newInstance(1280, 960, ImageFormat.JPEG, 2).apply {
            setOnImageAvailableListener({ reader ->
                val img = reader.acquireLatestImage() ?: return@setOnImageAvailableListener
                val buf = img.planes[0].buffer
                val bytes = ByteArray(buf.remaining())
                buf.get(bytes)
                img.close()
                logger.saveKeyframe(bytes, hal.lastQuat, hal.lastLux)
                runOnUiThread { keyframeCount = logger.frameCount }
            }, bgHandler)
        }

        try {
            cm.openCamera(camId, object : CameraDevice.StateCallback() {
                override fun onOpened(device: CameraDevice) {
                    cameraDevice = device
                    val targets = listOf(yuvReader!!.surface, jpegReader!!.surface)
                    @Suppress("DEPRECATION")
                    device.createCaptureSession(targets, object : CameraCaptureSession.StateCallback() {
                        override fun onConfigured(session: CameraCaptureSession) {
                            captureSession = session
                            applyRepeatingPreview()
                        }
                        override fun onConfigureFailed(session: CameraCaptureSession) {
                            runOnUiThread { statusText = "Camera session configure failed" }
                        }
                    }, bgHandler)
                }
                override fun onDisconnected(device: CameraDevice) { device.close() }
                override fun onError(device: CameraDevice, error: Int) { device.close() }
            }, bgHandler)
        } catch (e: Exception) {
            statusText = "Camera deferred (${e.message?.take(40)}). Unlock & tap screen."
        }
    }

    private fun applyRepeatingPreview() {
        val dev = cameraDevice ?: return
        val session = captureSession ?: return
        val yuvSurface = yuvReader?.surface ?: return
        bgHandler?.post {
            try {
                val cm = getSystemService(Context.CAMERA_SERVICE) as CameraManager
                val chars = activeCamId?.let { cm.getCameraCharacteristics(it) }
                val evRange = chars?.get(CameraCharacteristics.CONTROL_AE_COMPENSATION_RANGE)
                val maxFocus = chars?.get(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE) ?: 10f
                val activeRect = chars?.get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE)

                val req = dev.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply {
                    addTarget(yuvSurface)
                    if (activeRect != null && zoomFactor > 1.01f) {
                        val cx = activeRect.centerX()
                        val cy = activeRect.centerY()
                        val cw = (activeRect.width() / zoomFactor).toInt()
                        val ch = (activeRect.height() / zoomFactor).toInt()
                        set(
                            CaptureRequest.SCALER_CROP_REGION,
                            android.graphics.Rect(cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2),
                        )
                    } else if (activeRect != null) {
                        set(CaptureRequest.SCALER_CROP_REGION, activeRect)
                    }
                    set(CaptureRequest.CONTROL_MODE, CaptureRequest.CONTROL_MODE_AUTO)
                    set(CaptureRequest.CONTROL_AE_MODE, CaptureRequest.CONTROL_AE_MODE_ON)
                    if (evRange != null) {
                        val clampedEv = exposureEv.coerceIn(evRange.lower, evRange.upper)
                        set(CaptureRequest.CONTROL_AE_EXPOSURE_COMPENSATION, clampedEv)
                    }
                    if (autoFocusEnabled) {
                        set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE)
                    } else {
                        set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_OFF)
                        set(CaptureRequest.LENS_FOCUS_DISTANCE, focusDist.coerceIn(0f, maxFocus))
                    }
                    set(
                        CaptureRequest.FLASH_MODE,
                        if (flashEnabled) CaptureRequest.FLASH_MODE_TORCH else CaptureRequest.FLASH_MODE_OFF,
                    )
                }
                session.setRepeatingRequest(req.build(), null, bgHandler)
            } catch (e: Exception) {
                android.util.Log.e("EdgeCAD", "applyRepeatingPreview failed", e)
            }
        }
    }

    private fun computeSensorRotationDeg(accel: FloatArray): Int {
        val ax = accel[0]
        val ay = accel[1]
        return if (kotlin.math.abs(ax) > kotlin.math.abs(ay)) {
            if (ax >= 0f) 0 else 180
        } else {
            if (ay >= 0f) 90 else 270
        }
    }

    private fun handleControlCommand(cmd: JSONObject) {
        when (cmd.optString("cmd")) {
            "set_camera" -> {
                if (cmd.has("exposure_ev")) exposureEv = cmd.getInt("exposure_ev")
                if (cmd.has("edge_thresh")) manualEdgeThresh = cmd.getInt("edge_thresh")
                if (cmd.has("auto_focus")) autoFocusEnabled = cmd.getBoolean("auto_focus")
                if (cmd.has("focus_dist")) focusDist = cmd.getDouble("focus_dist").toFloat()
                if (cmd.has("flash")) flashEnabled = cmd.getBoolean("flash")
                if (cmd.has("zoom")) zoomFactor = cmd.getDouble("zoom").toFloat().coerceIn(1.0f, 4.0f)
                applyRepeatingPreview()
                runOnUiThread {
                    statusText = "Cam: EV=$exposureEv | Edge=$manualEdgeThresh | AF=$autoFocusEnabled | Flash=$flashEnabled"
                }
            }
            "action" -> {
                when (cmd.optString("type")) {
                    "switch_cam" -> {
                        val nextId = cmd.optString("camera_id", "0")
                        runOnUiThread {
                            captureSession?.close(); captureSession = null
                            cameraDevice?.close(); cameraDevice = null
                            yuvReader?.close(); yuvReader = null
                            jpegReader?.close(); jpegReader = null
                            openBackCamera(nextId)
                            statusText = "Switched to Camera ID $nextId"
                        }
                    }
                    "start_scan" -> runOnUiThread {
                        if (!isRecording) {
                            val c = caps ?: return@runOnUiThread
                            val dir = logger.startSession(c, hal.magOffset)
                            isRecording = true
                            keyframeCount = 0
                            statusText = "Logging -> ${dir.name}"
                        }
                    }
                    "stop_scan" -> runOnUiThread {
                        if (isRecording) {
                            isRecording = false
                            logger.stopSession()
                            statusText = "Session saved ($keyframeCount keyframes)"
                        }
                    }
                    "keyframe" -> if (isRecording) triggerKeyframe("PC_GUI")
                    "cal_mag" -> runOnUiThread {
                        if (!isCalibrating) {
                            hal.beginHardIronCalibration()
                            isCalibrating = true
                            statusText = "Rotate phone in Figure-8..."
                        } else {
                            val off = hal.finishHardIronCalibration()
                            isCalibrating = false
                            statusText = "Mag Offset=(${off[0].toInt()},${off[1].toInt()},${off[2].toInt()})"
                        }
                    }
                }
            }
        }
    }

    private fun triggerKeyframe(source: String) {
        val dev = cameraDevice ?: return
        val session = captureSession ?: return
        val jpegSurface = jpegReader?.surface ?: return
        logger.logContext(hal.lastLux, source, fpsValue)
        val req = dev.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE).apply {
            addTarget(jpegSurface)
        }
        session.capture(req.build(), null, bgHandler)
    }
}
