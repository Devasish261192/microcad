package com.microcad.edgecapture.vision

import android.graphics.Bitmap
import android.graphics.Color
import java.nio.ByteBuffer
import kotlin.math.abs

/**
 * Processes only the Camera2 YUV_420_888 Y (luminance) plane with lux-adaptive thresholds
 * and renders pure white (#FFFFFF) wireframe contours onto a #000000 AMOLED bitmap.
 */
object EdgeYPlaneProcessor {

    fun luxToEdgeThreshold(lux: Float): Int {
        return when {
            lux < 30f -> 38
            lux < 200f -> 58
            else -> 80
        }
    }

    fun renderYPlaneEdges(
        yBuffer: ByteBuffer,
        rowStride: Int,
        width: Int,
        height: Int,
        lux: Float,
        outPixels: IntArray,
        outBitmap: Bitmap,
    ) {
        val thresh = luxToEdgeThreshold(lux)
        yBuffer.rewind()
        val total = yBuffer.remaining()
        val yBytes = ByteArray(total)
        yBuffer.get(yBytes)

        // Zero-fill pure #000000 AMOLED black
        outPixels.fill(Color.BLACK)

        for (y in 1 until height - 1) {
            val row = y * rowStride
            val rowPrev = (y - 1) * rowStride
            val rowNext = (y + 1) * rowStride
            val outRow = y * width

            for (x in 1 until width - 1) {
                val gx = (yBytes[row + x + 1].toInt() and 0xFF) - (yBytes[row + x - 1].toInt() and 0xFF)
                val gy = (yBytes[rowNext + x].toInt() and 0xFF) - (yBytes[rowPrev + x].toInt() and 0xFF)
                if (abs(gx) + abs(gy) >= thresh) {
                    outPixels[outRow + x] = Color.WHITE
                }
            }
        }
        outBitmap.setPixels(outPixels, 0, width, 0, 0, width, height)
    }
}
