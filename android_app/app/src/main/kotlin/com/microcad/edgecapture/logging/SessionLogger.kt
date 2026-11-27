package com.microcad.edgecapture.logging

import android.content.Context
import android.os.Build
import android.os.SystemClock
import com.microcad.edgecapture.hal.HalCapabilities
import org.json.JSONObject
import java.io.BufferedWriter
import java.io.File
import java.io.FileWriter
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class SessionLogger(private val context: Context) {

    var sessionDir: File? = null
        private set
    private var keyframesDir: File? = null
    private var imuWriter: BufferedWriter? = null
    private var contextWriter: BufferedWriter? = null
    private var frameIndexWriter: BufferedWriter? = null
    var frameCount = 0
        private set

    fun startSession(caps: HalCapabilities, magOffset: FloatArray): File {
        val stamp = SimpleDateFormat("yyyyMMdd_HHmm", Locale.US).format(Date())
        val root = File(context.getExternalFilesDir(null), "sessions/SESSION_$stamp")
        val kfDir = File(root, "keyframes")
        kfDir.mkdirs()

        sessionDir = root
        keyframesDir = kfDir
        frameCount = 0

        val profile = JSONObject().apply {
            put("model", Build.MODEL)
            put("soc", Build.HARDWARE)
            put("ram_mb", caps.ramMb)
            put("ram_tier", caps.ramTier)
            put("os_mode", "APK_EDGE_CAPTURE")
            put("vio_fallback_active", caps.vioFallbackActive)
            put("timestamp_source", caps.timestampSource)
            put("mag_offsets", listOf(magOffset[0], magOffset[1], magOffset[2]))
        }
        File(root, "device_profile.json").writeText(profile.toString(2))

        imuWriter = BufferedWriter(FileWriter(File(root, "imu_calibrated.csv"))).apply {
            write("elapsedRealtimeNanos,ax,ay,az,gx,gy,gz,mx_cal,my_cal,mz_cal\n")
        }
        contextWriter = BufferedWriter(FileWriter(File(root, "context_telemetry.csv"))).apply {
            write("elapsedRealtimeNanos,lux,trigger_event,cpu_temp_C,cpu_freq_MHz,fps\n")
        }
        frameIndexWriter = BufferedWriter(FileWriter(File(kfDir, "frame_index.csv"))).apply {
            write("filename,timestamp,qx,qy,qz,qw,lux\n")
        }
        return root
    }

    fun logImu(nanos: Long, a: FloatArray, g: FloatArray, m: FloatArray) {
        imuWriter?.write(
            "$nanos,${a[0]},${a[1]},${a[2]},${g[0]},${g[1]},${g[2]},${m[0]},${m[1]},${m[2]}\n"
        )
    }

    fun logContext(lux: Float, triggerEvent: String, fps: Float) {
        val nanos = SystemClock.elapsedRealtimeNanos()
        contextWriter?.write("$nanos,$lux,$triggerEvent,-1.0,-1.0,$fps\n")
    }

    fun saveKeyframe(jpegBytes: ByteArray, quat: FloatArray, lux: Float): String? {
        val dir = keyframesDir ?: return null
        frameCount += 1
        val ts = SystemClock.elapsedRealtimeNanos()
        val name = String.format(Locale.US, "frame_%04d_%d.jpg", frameCount, ts)
        File(dir, name).writeBytes(jpegBytes)
        frameIndexWriter?.write(
            "$name,$ts,${quat[0]},${quat[1]},${quat[2]},${quat[3]},$lux\n"
        )
        return name
    }

    fun stopSession() {
        imuWriter?.flush(); imuWriter?.close(); imuWriter = null
        contextWriter?.flush(); contextWriter?.close(); contextWriter = null
        frameIndexWriter?.flush(); frameIndexWriter?.close(); frameIndexWriter = null
    }
}
