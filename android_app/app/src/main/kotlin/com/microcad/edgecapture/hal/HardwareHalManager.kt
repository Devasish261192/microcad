package com.microcad.edgecapture.hal

import android.app.ActivityManager
import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.os.Build
import kotlin.math.max
import kotlin.math.min

data class HalCapabilities(
    val hasGyro: Boolean,
    val hasMag: Boolean,
    val hasLight: Boolean,
    val hasProximity: Boolean,
    val vioFallbackActive: Boolean,
    val ramMb: Long,
    val ramTier: String,
    val cameraIntrinsics: FloatArray?,
    val timestampSource: Int,
)

class HardwareHalManager(private val context: Context) : SensorEventListener {

    private val sensorManager = context.getSystemService(Context.SENSOR_SERVICE) as SensorManager
    private val activityManager = context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
    private val cameraManager = context.getSystemService(Context.CAMERA_SERVICE) as CameraManager

    // 3D Hard-Iron calibration state: Offset = (max + min) / 2
    private var magMin = floatArrayOf(Float.POSITIVE_INFINITY, Float.POSITIVE_INFINITY, Float.POSITIVE_INFINITY)
    private var magMax = floatArrayOf(Float.NEGATIVE_INFINITY, Float.NEGATIVE_INFINITY, Float.NEGATIVE_INFINITY)
    var magOffset = floatArrayOf(0f, 0f, 0f)
        private set
    var isCalibratingMag = false

    @Volatile var lastAccel = floatArrayOf(0f, 0f, 0f)
    @Volatile var lastGyro = floatArrayOf(0f, 0f, 0f)
    @Volatile var lastMagCal = floatArrayOf(0f, 0f, 0f)
    @Volatile var lastQuat = floatArrayOf(0f, 0f, 0f, 1f)
    @Volatile var lastLux = 150f
    @Volatile var lastProximityCm = 5f

    var onImuSample: ((Long, FloatArray, FloatArray, FloatArray) -> Unit)? = null
    var onProximityNear: (() -> Unit)? = null

    fun probeCapabilities(cameraId: String?): HalCapabilities {
        val hasGyro = sensorManager.getDefaultSensor(Sensor.TYPE_GYROSCOPE) != null
        val hasMag = sensorManager.getDefaultSensor(Sensor.TYPE_MAGNETIC_FIELD) != null
        val hasLight = sensorManager.getDefaultSensor(Sensor.TYPE_LIGHT) != null
        val hasProximity = sensorManager.getDefaultSensor(Sensor.TYPE_PROXIMITY) != null

        val memInfo = ActivityManager.MemoryInfo()
        activityManager.getMemoryInfo(memInfo)
        val ramMb = memInfo.totalMem / (1024L * 1024L)
        val ramTier = if (ramMb >= 5500L) "high_6gb_plus" else "low_capture_only"

        var intrinsics: FloatArray? = null
        var tsSource = CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE_UNKNOWN
        if (cameraId != null) {
            val chars = cameraManager.getCameraCharacteristics(cameraId)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                intrinsics = chars.get(CameraCharacteristics.LENS_INTRINSIC_CALIBRATION)
            }
            tsSource = chars.get(CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE)
                ?: CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE_UNKNOWN
        }

        return HalCapabilities(
            hasGyro = hasGyro,
            hasMag = hasMag,
            hasLight = hasLight,
            hasProximity = hasProximity,
            vioFallbackActive = !hasGyro || !hasMag,
            ramMb = ramMb,
            ramTier = ramTier,
            cameraIntrinsics = intrinsics,
            timestampSource = tsSource,
        )
    }

    fun startSensors() {
        val rateUs = 10_000 // 100 Hz target
        listOf(
            Sensor.TYPE_ACCELEROMETER,
            Sensor.TYPE_GYROSCOPE,
            Sensor.TYPE_MAGNETIC_FIELD,
            Sensor.TYPE_ROTATION_VECTOR,
            Sensor.TYPE_LIGHT,
            Sensor.TYPE_PROXIMITY,
        ).forEach { type ->
            sensorManager.getDefaultSensor(type)?.let { sensor ->
                sensorManager.registerListener(this, sensor, rateUs)
            }
        }
    }

    fun stopSensors() {
        sensorManager.unregisterListener(this)
    }

    fun beginHardIronCalibration() {
        magMin = floatArrayOf(Float.POSITIVE_INFINITY, Float.POSITIVE_INFINITY, Float.POSITIVE_INFINITY)
        magMax = floatArrayOf(Float.NEGATIVE_INFINITY, Float.NEGATIVE_INFINITY, Float.NEGATIVE_INFINITY)
        isCalibratingMag = true
    }

    fun finishHardIronCalibration(): FloatArray {
        isCalibratingMag = false
        if (magMin[0].isFinite() && magMax[0].isFinite()) {
            magOffset = floatArrayOf(
                (magMax[0] + magMin[0]) / 2f,
                (magMax[1] + magMin[1]) / 2f,
                (magMax[2] + magMin[2]) / 2f,
            )
        }
        return magOffset
    }

    override fun onSensorChanged(event: SensorEvent) {
        when (event.sensor.type) {
            Sensor.TYPE_ACCELEROMETER -> {
                lastAccel = event.values.copyOf(3)
                onImuSample?.invoke(event.timestamp, lastAccel, lastGyro, lastMagCal)
            }
            Sensor.TYPE_GYROSCOPE -> {
                lastGyro = event.values.copyOf(3)
            }
            Sensor.TYPE_MAGNETIC_FIELD -> {
                val raw = event.values
                if (isCalibratingMag) {
                    for (i in 0..2) {
                        magMin[i] = min(magMin[i], raw[i])
                        magMax[i] = max(magMax[i], raw[i])
                    }
                }
                lastMagCal = floatArrayOf(
                    raw[0] - magOffset[0],
                    raw[1] - magOffset[1],
                    raw[2] - magOffset[2],
                )
            }
            Sensor.TYPE_ROTATION_VECTOR -> {
                val q = FloatArray(4)
                SensorManager.getQuaternionFromVector(q, event.values)
                // Store as [qx, qy, qz, qw]
                lastQuat = floatArrayOf(q[1], q[2], q[3], q[0])
            }
            Sensor.TYPE_LIGHT -> {
                lastLux = event.values[0]
            }
            Sensor.TYPE_PROXIMITY -> {
                val prev = lastProximityCm
                lastProximityCm = event.values[0]
                if (prev >= 1f && lastProximityCm < 1f) {
                    onProximityNear?.invoke()
                }
            }
        }
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit
}
