package com.zendo.app.collectors

import com.zendo.app.data.Event
import com.zendo.app.data.EventDao
import com.zendo.app.data.WsClient
import kotlinx.coroutines.*
import kotlinx.coroutines.channels.Channel
import kotlinx.serialization.json.Json

class EventPipeline(
    private val dao: EventDao,
    private val wsClient: WsClient?
) {
    private val channel = Channel<Event>(Channel.UNLIMITED)
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var lastEvent: Pair<String, Long>? = null // (eventType, epochMs)
    private val json = Json { ignoreUnknownKeys = true; encodeDefaults = true }

    fun offer(event: Event) {
        channel.trySend(event)
    }

    fun start() {
        scope.launch {
            for (event in channel) {
                process(event)
            }
        }
    }

    fun stop() {
        scope.cancel()
        channel.close()
    }

    private suspend fun process(event: Event) {
        // Dedup: same eventType within 1 second
        val now = System.currentTimeMillis()
        lastEvent?.let { (prevType, prevTime) ->
            if (prevType == event.eventType && now - prevTime < 1000) return
        }
        lastEvent = event.eventType to now

        // Write to local DB
        dao.insert(event)

        // Send via WebSocket (serialize Event to JSON)
        wsClient?.send(event.eventType, json.encodeToString(Event.serializer(), event))
    }
}
