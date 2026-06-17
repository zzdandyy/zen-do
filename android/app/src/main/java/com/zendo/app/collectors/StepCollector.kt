package com.zendo.app.collectors

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.SystemClock
import com.zendo.app.data.Event
import kotlinx.coroutines.*
import org.json.JSONObject

class StepCollector(
    private val context: Context,
    private val pipeline: EventPipeline,
    private val intervalMs: Long = 120_000L, // 2 minutes
    private val minDelta: Int = 50 // minimum step change to emit
) : EventCollector {
    override val name = "Steps"

    private val sensorManager = context.getSystemService(Context.SENSOR_SERVICE) as SensorManager
    private val stepSensor = sensorManager.getDefaultSensor(Sensor.TYPE_STEP_COUNTER)
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var lastSteps = -1
    private var lastEmittedSteps = -1
    private var isRunning = false

    // Passive listener — only reads current value, does NOT emit events
    private val listener = object : SensorEventListener {
        override fun onSensorChanged(event: SensorEvent) {
            if (!isRunning) return
            lastSteps = event.values[0].toInt()
        }

        override fun onAccuracyChanged(sensor: Sensor, accuracy: Int) {}
    }

    override fun start() {
        if (stepSensor == null) return
        isRunning = true
        // Register listener at low frequency — only to track latest value
        sensorManager.registerListener(listener, stepSensor, SensorManager.SENSOR_DELAY_UI)
        // Periodic snapshot with delta threshold
        scope.launch {
            while (isActive && isRunning) {
                delay(intervalMs)
                val current = lastSteps
                if (current > 0 && (current - lastEmittedSteps) >= minDelta) {
                    lastEmittedSteps = current
                    pipeline.offer(Event.create(
                        eventType = "android.sensor.steps",
                        rawData = JSONObject().apply {
                            put("cumulative_steps", current)
                            put("since_boot_ms", SystemClock.elapsedRealtime())
                            put("source", "counter_sensor")
                        }.toString()
                    ))
                }
            }
        }
    }

    override fun stop() {
        isRunning = false
        scope.cancel()
        try { sensorManager.unregisterListener(listener) } catch (_: Exception) {}
    }
}
