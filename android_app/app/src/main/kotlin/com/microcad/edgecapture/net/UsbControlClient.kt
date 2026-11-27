package com.microcad.edgecapture.net

import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.InetSocketAddress
import java.net.Socket
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Receives JSON camera/scan control commands from the PC Desktop GUI over USB ADB (port 5006).
 */
class UsbControlClient(private var hostIp: String = "127.0.0.1", private val port: Int = 5006) {

    private val running = AtomicBoolean(false)
    private var worker: Thread? = null

    fun start(ip: String = hostIp, onCommand: (JSONObject) -> Unit) {
        if (running.get()) return
        hostIp = ip
        running.set(true)
        worker = Thread {
            while (running.get()) {
                var sock: Socket? = null
                try {
                    sock = Socket()
                    sock.connect(InetSocketAddress(hostIp, port), 2000)
                    val reader = BufferedReader(InputStreamReader(sock.getInputStream()))
                    while (running.get()) {
                        val line = reader.readLine() ?: break
                        if (line.isNotBlank()) {
                            onCommand(JSONObject(line))
                        }
                    }
                } catch (_: Exception) {
                    try { sock?.close() } catch (_: Exception) {}
                    if (running.get()) Thread.sleep(1000)
                }
            }
        }.apply { start() }
    }

    fun stop() {
        running.set(false)
        worker?.interrupt()
        worker = null
    }
}
