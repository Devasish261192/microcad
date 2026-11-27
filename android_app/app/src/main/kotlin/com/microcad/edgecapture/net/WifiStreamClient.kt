package com.microcad.edgecapture.net

import java.io.BufferedOutputStream
import java.io.DataOutputStream
import java.net.InetSocketAddress
import java.net.Socket
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Non-blocking TCP telemetry + dual-frame (RGB + AMOLED Edge) streamer over local Wi-Fi.
 * Drops oldest queued frame if network lags so the camera viewfinder never stalls.
 */
class WifiStreamClient(private var hostIp: String, private val port: Int = 5005) {

    private data class Packet(val metaJson: ByteArray, val rgbJpeg: ByteArray, val edgePng: ByteArray)

    private val running = AtomicBoolean(false)
    private val queue = ArrayBlockingQueue<Packet>(2)
    private var worker: Thread? = null

    var isConnected: Boolean = false
        private set

    fun start(ip: String = hostIp) {
        if (running.get()) return
        hostIp = ip
        running.set(true)
        worker = Thread {
            while (running.get()) {
                var sock: Socket? = null
                try {
                    sock = Socket()
                    sock.connect(InetSocketAddress(hostIp, port), 2000)
                    sock.tcpNoDelay = true
                    isConnected = true
                    val out = DataOutputStream(BufferedOutputStream(sock.getOutputStream(), 65536))
                    while (running.get()) {
                        val pkt = queue.poll()
                        if (pkt == null) {
                            Thread.sleep(5)
                            continue
                        }
                        out.writeInt(pkt.metaJson.size)
                        out.write(pkt.metaJson)
                        out.writeInt(pkt.rgbJpeg.size)
                        out.write(pkt.rgbJpeg)
                        out.writeInt(pkt.edgePng.size)
                        out.write(pkt.edgePng)
                        out.flush()
                    }
                } catch (_: Exception) {
                    isConnected = false
                    try { sock?.close() } catch (_: Exception) {}
                    if (running.get()) Thread.sleep(1000)
                }
            }
            isConnected = false
        }.apply { start() }
    }

    fun offerFrame(metaJson: String, rgbJpeg: ByteArray, edgePng: ByteArray) {
        if (!running.get()) return
        val pkt = Packet(metaJson.toByteArray(Charsets.UTF_8), rgbJpeg, edgePng)
        if (!queue.offer(pkt)) {
            queue.poll()
            queue.offer(pkt)
        }
    }

    fun stop() {
        running.set(false)
        worker?.interrupt()
        worker = null
        queue.clear()
        isConnected = false
    }
}
