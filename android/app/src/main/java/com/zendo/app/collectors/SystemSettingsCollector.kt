package com.zendo.app.collectors

import android.content.ContentResolver
import android.content.Context
import android.database.ContentObserver
import android.media.AudioManager
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import com.zendo.app.data.Event
import kotlinx.coroutines.*
import org.json.JSONObject

class SystemSettingsCollector(
    private val context: Context,
    private val pipeline: EventPipeline
) : EventCollector {
    override val name = "SystemSettings"

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val intervalMs = 30_000L
    private var running = false
    private var lastDndMode: Int = -1
    private var lastBrightness: Int = -1
    private var lastAutoBrightness: Int = -1
    private var lastEmittedBrightness: Int = -1
    private var lastBrightnessTime: Long = 0L

    override fun start() {
        running = true
        // Brightness observer
        context.contentResolver.registerContentObserver(
            Settings.System.CONTENT_URI, true,
            object : ContentObserver(Handler(Looper.getMainLooper())) {
                override fun onChange(selfChange: Boolean, uri: Uri?) {
                    checkBrightness()
                }
            }
        )
        // DND poll
        scope.launch {
            while (running) {
                checkDnd()
                delay(intervalMs)
            }
        }
        // Initial reads
        checkBrightness()
        checkDnd()
    }

    private fun checkBrightness() {
        val cr = context.contentResolver
        try {
            val brightness = Settings.System.getInt(cr, Settings.System.SCREEN_BRIGHTNESS)
            val autoMode = if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.JELLY_BEAN_MR1) {
                Settings.System.getInt(cr, Settings.System.SCREEN_BRIGHTNESS_MODE)
            } else -1

            if (brightness != lastBrightness || autoMode != lastAutoBrightness) {
                lastBrightness = brightness
                lastAutoBrightness = autoMode

                // Gate: emit only on >20% change (relative to max 255) or 10min cooldown
                val now = System.currentTimeMillis()
                val pct = brightness.toFloat() / 255f
                val lastPct = lastEmittedBrightness.toFloat() / 255f
                val changedEnough = lastEmittedBrightness < 0 ||
                    kotlin.math.abs(pct - lastPct) >= 0.20f
                val cooldownExpired = (now - lastBrightnessTime) >= 600_000L  // 10 min

                if (changedEnough || cooldownExpired) {
                    lastEmittedBrightness = brightness
                    lastBrightnessTime = now
                    pipeline.offer(Event.create(
                        eventType = "android.device.brightness",
                        rawData = JSONObject().apply {
                            put("level", brightness)
                            put("max", 255)
                            put("auto", autoMode == Settings.System.SCREEN_BRIGHTNESS_MODE_AUTOMATIC)
                        }.toString()
                    ))
                }
            }
        } catch (_: Exception) {}
    }

    private var lastDndTime = 0L

    private fun checkDnd() {
        try {
            val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as android.app.NotificationManager
            val filter = nm.currentInterruptionFilter
            val mode = when (filter) {
                android.app.NotificationManager.INTERRUPTION_FILTER_ALL -> "all"
                android.app.NotificationManager.INTERRUPTION_FILTER_PRIORITY -> "priority"
                android.app.NotificationManager.INTERRUPTION_FILTER_NONE -> "none"
                android.app.NotificationManager.INTERRUPTION_FILTER_ALARMS -> "alarms"
                else -> "unknown"
            }
            val now = System.currentTimeMillis()
            // Only emit on actual mode change, with 5-minute cooldown
            if (filter != lastDndMode && (now - lastDndTime) >= 300_000L) {
                lastDndMode = filter
                lastDndTime = now
                pipeline.offer(Event.create(
                    eventType = "android.device.dnd_changed",
                    rawData = JSONObject().apply {
                        put("mode", mode)
                    }.toString()
                ))
            }
        } catch (_: Exception) {}
    }

    override fun stop() {
        running = false
        scope.cancel()
    }
}
