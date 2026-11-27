package com.microcad.edgecapture.vision

import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.ImageFormat
import android.graphics.Rect
import android.graphics.YuvImage
import android.media.Image
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import kotlin.math.abs

/**
 * Processes only the Camera2 YUV_420_888 Y (luminance) plane with lux-adaptive thresholds
 * and renders pure white (#FFFFFF) wireframe contours onto a #000000 AMOLED bitmap (portrait-rotated).
 */
object EdgeYPlaneProcessor {

    fun luxToEdgeThreshold(lux: Float): Int {
        return when {
            lux < 30f -> 14
            lux < 200f -> 20
            else -> 28
        }
    }

    /**
     * Reads [width]x[height] landscape Y-plane and writes 90-deg CW rotated
     * [height]x[width] portrait wireframe into [outBitmap].
     */
    fun renderYPlaneEdges(
        yBuffer: ByteBuffer,
        rowStride: Int,
        width: Int,
        height: Int,
        lux: Float,
        outPixels: IntArray,
        outBitmap: Bitmap,
        manualThreshold: Int = -1,
    ) {
        val thresh = if (manualThreshold > 0) manualThreshold else luxToEdgeThreshold(lux)
        yBuffer.rewind()
        val yBytes = ByteArray(yBuffer.remaining())
        yBuffer.get(yBytes)

        // Zero-fill pure #000000 AMOLED black
        outPixels.fill(Color.BLACK)

        val outW = height
        for (y in 1 until height - 1) {
            val row = y * rowStride
            val rowPrev = (y - 1) * rowStride
            val rowNext = (y + 1) * rowStride
            val dstX = height - 1 - y

            for (x in 1 until width - 1) {
                val gx = (yBytes[row + x + 1].toInt() and 0xFF) - (yBytes[row + x - 1].toInt() and 0xFF)
                val gy = (yBytes[rowNext + x].toInt() and 0xFF) - (yBytes[rowPrev + x].toInt() and 0xFF)
                if (abs(gx) + abs(gy) >= thresh) {
                    outPixels[x * outW + dstX] = Color.WHITE
                }
            }
        }
        outBitmap.setPixels(outPixels, 0, outW, 0, 0, outW, width)
    }

    fun yuvImageToJpeg(image: Image, quality: Int = 70): ByteArray {
        val w = image.width
        val h = image.height
        val yPlane = image.planes[0]
        val uPlane = image.planes[1]
        val vPlane = image.planes[2]

        val yBuf = yPlane.buffer.duplicate().apply { rewind() }
        val uBuf = uPlane.buffer.duplicate().apply { rewind() }
        val vBuf = vPlane.buffer.duplicate().apply { rewind() }

        val nv21 = ByteArray(w * h * 3 / 2)
        val yRowStride = yPlane.rowStride
        var pos = 0
        if (yRowStride == w) {
            yBuf.get(nv21, 0, w * h)
            pos = w * h
        } else {
            val rowBytes = ByteArray(yRowStride)
            for (r in 0 until h) {
                yBuf.get(rowBytes, 0, minOf(yRowStride, yBuf.remaining()))
                System.arraycopy(rowBytes, 0, nv21, pos, w)
                pos += w
            }
        }

        val uvRowStride = uPlane.rowStride
        val uvPixelStride = uPlane.pixelStride
        val chromaH = h / 2
        val chromaW = w / 2
        for (r in 0 until chromaH) {
            for (c in 0 until chromaW) {
                val idx = r * uvRowStride + c * uvPixelStride
                nv21[pos++] = vBuf.get(minOf(idx, vBuf.limit() - 1))
                nv21[pos++] = uBuf.get(minOf(idx, uBuf.limit() - 1))
            }
        }

        val yuv = YuvImage(nv21, ImageFormat.NV21, w, h, null)
        val baos = ByteArrayOutputStream()
        yuv.compressToJpeg(Rect(0, 0, w, h), quality, baos)
        return baos.toByteArray()
    }
}
