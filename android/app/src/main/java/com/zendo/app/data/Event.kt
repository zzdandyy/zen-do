package com.zendo.app.data

import androidx.room.Entity
import androidx.room.PrimaryKey
import kotlinx.serialization.Serializable

@Serializable
@Entity(tableName = "events")
data class Event(
    @PrimaryKey val id: String,
    val userId: String,
    val timestamp: Long,
    val source: String,    // mobile | desktop | server
    val eventType: String,
    val rawData: String,   // JSON string
    val createdAt: Long = System.currentTimeMillis(),
) {
    companion object {
        fun create(
            eventType: String,
            rawData: String,
            userId: String = "default",
            source: String = "mobile",
        ): Event {
            val now = System.currentTimeMillis()
            return Event(
                id = "${userId}-${eventType}-${now}-${(Math.random() * 10000).toInt()}",
                userId = userId,
                timestamp = now,
                source = source,
                eventType = eventType,
                rawData = rawData,
                createdAt = now,
            )
        }
    }
}
