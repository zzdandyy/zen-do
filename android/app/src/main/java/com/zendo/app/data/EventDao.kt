package com.zendo.app.data

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query

@Dao
interface EventDao {
    @Insert(onConflict = OnConflictStrategy.IGNORE)
    suspend fun insert(event: Event)

    @Insert(onConflict = OnConflictStrategy.IGNORE)
    suspend fun insertAll(events: List<Event>)

    @Query("SELECT * FROM events WHERE userId = :userId AND timestamp < :before ORDER BY timestamp DESC LIMIT :limit")
    suspend fun query(userId: String, before: Long, limit: Int = 200): List<Event>

    @Query("SELECT * FROM events WHERE userId = :userId AND timestamp >= :startOfDay AND timestamp < :endOfDay ORDER BY timestamp ASC")
    suspend fun queryDay(userId: String, startOfDay: Long, endOfDay: Long): List<Event>

    @Query("SELECT COUNT(*) FROM events WHERE id = :id")
    suspend fun exists(id: String): Int

    @Query("DELETE FROM events WHERE timestamp < :before")
    suspend fun prune(before: Long)
}
