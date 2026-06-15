package com.zendo.app.data

import android.util.Log
import kotlinx.coroutines.*
import kotlinx.coroutines.channels.Channel
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.*

class WsClient(
    private val serverUrl: String,
    private val userId: String,
) {
    private val client = OkHttpClient()
    private var ws: WebSocket? = null
    private val scope = CoroutineScope(Dispatchers.IO + SupervisorJob())
    private val json = Json { ignoreUnknownKeys = true }

    private val _incoming = Channel<WsMessage>(Channel.BUFFERED)
    val incoming: Channel<WsMessage> = _incoming

    private var connected = false
    private var reconnectJob: Job? = null

    data class WsMessage(
        val type: String,
        val payload: JsonObject,
    )

    fun connect() {
        reconnectJob?.cancel()
        reconnectJob = scope.launch {
            while (isActive) {
                try {
                    val request = Request.Builder()
                        .url("$serverUrl/ws/$userId/mobile")
                        .build()

                    // Wait for onOpen to confirm connection
                    val connectedFlag = kotlinx.coroutines.CompletableDeferred<Boolean>()
                    ws = client.newWebSocket(request, object : WebSocketListener() {
                        override fun onOpen(webSocket: WebSocket, response: Response) {
                            connected = true
                            connectedFlag.complete(true)
                            Log.i(TAG, "Connected")
                        }

                        override fun onMessage(webSocket: WebSocket, text: String) {
                            try {
                                val obj = json.decodeFromString<JsonObject>(text)
                                val type = obj["msg_type"]?.jsonPrimitive?.content ?: return
                                val payload = obj["payload"] as? JsonObject ?: return
                                _incoming.trySend(WsMessage(type, payload))
                            } catch (e: Exception) {
                                Log.w(TAG, "Parse error: ${e.message}")
                            }
                        }

                        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                            connected = false
                            connectedFlag.complete(false)
                            Log.w(TAG, "Disconnected: ${t.message}")
                        }

                        override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                            connected = false
                            Log.w(TAG, "Closed: $code $reason")
                        }
                    })

                    // Wait for connection (or failure)
                    val ok = connectedFlag.await()
                    if (!ok) {
                        delay(5000)
                        continue
                    }

                    // Keep alive until disconnected
                    while (connected && isActive) {
                        delay(5000)
                    }
                } catch (_: Exception) {}
                delay(5000) // Reconnect delay
            }
        }
    }

    fun send(eventType: String, eventId: String, rawData: String) {
        val msg = """
            {"msg_type":"event","sender":"mobile","payload":{"event_id":"$eventId","event_type":"$eventType","raw":$rawData}}
        """.trimIndent()
        Log.i(TAG, "SEND $eventType | $rawData")
        ws?.send(msg)
    }

    companion object {
        const val TAG = "ZendoWs"
    }

    fun disconnect() {
        reconnectJob?.cancel()
        ws?.close(1000, "bye")
        ws = null
        connected = false
    }

    fun isConnected(): Boolean = connected
}
