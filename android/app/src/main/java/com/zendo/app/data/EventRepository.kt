package com.zendo.app.data

import android.content.Context
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.time.LocalDate
import java.time.ZoneOffset

class EventRepository(context: Context, private val userId: String) {
    private val db = AppDatabase.get(context)
    private val dao = db.eventDao()
    private val json = Json { ignoreUnknownKeys = true }

    private val _events = MutableStateFlow<List<Event>>(emptyList())
    val events: StateFlow<List<Event>> = _events

    suspend fun insert(event: Event) {
        dao.insert(event)
    }

    suspend fun loadDay(date: LocalDate) {
        val start = date.atStartOfDay().toEpochSecond(ZoneOffset.UTC) * 1000
        val end = date.plusDays(1).atStartOfDay().toEpochSecond(ZoneOffset.UTC) * 1000
        _events.value = dao.queryDay(userId, start, end)
    }

    suspend fun processIncoming(msg: WsClient.WsMessage) {
        when (msg.type) {
            "event" -> {
                val raw = msg.payload.toString()
                val event = Event(
                    id = msg.payload["msg_id"]?.jsonPrimitive?.content
                        ?: java.util.UUID.randomUUID().toString(),
                    userId = userId,
                    timestamp = msg.payload["timestamp"]?.jsonPrimitive?.content?.toLongOrNull()
                        ?: System.currentTimeMillis(),
                    source = msg.payload["source"]?.jsonPrimitive?.content ?: "unknown",
                    eventType = msg.payload["event_type"]?.jsonPrimitive?.content ?: "unknown",
                    rawData = raw,
                )
                dao.insert(event)
            }
        }
    }
}
