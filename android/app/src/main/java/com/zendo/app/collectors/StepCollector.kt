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
import java.time.Instant

class StepCollector(
    private val context: Context,
    private val pipeline: EventPipeline,
    private val intervalMs: Long = 600_000L // 10 minutes
) : EventCollector {
    override val name = "Steps"

    private val sensorManager = context.getSystemService(Context.SENSOR_SERVICE) as SensorManager
    private val stepSensor = sensorManager.getDefaultSensor(Sensor.TYPE_STEP_COUNTER)
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var lastSteps = -1
    private var isRunning = false

    private val listener = object : SensorEventListener {
        override fun onSensorChanged(event: SensorEvent) {
            if (!isRunning) return
            val steps = event.values[0].toInt()
            if (lastSteps > 0 && steps != lastSteps) {
                val delta = steps - lastSteps
                if (delta > 0) {
                    pipeline.offer(Event(
                        timestamp = Instant.now().toString(),
                        eventType = "android.sensor.steps",
                        rawData = JSONObject().apply {
                            put("cumulative_steps", steps)
                            put("since_boot_ms", SystemClock.elapsedRealtime())
                            put("source", "counter_sensor")
                        }.toString()
                    ))
                }
            }
            lastSteps = steps
        }

        override fun onAccuracyChanged(sensor: Sensor, accuracy: Int) {}
    }

    override fun start() {
        if (stepSensor == null) return
        isRunning = true
        sensorManager.registerListener(listener, stepSensor, SensorManager.SENSOR_DELAY_NORMAL)
        // Periodic snapshot (step counter only updates on change, not polled)
        scope.launch {
            while (isActive && isRunning) {
                delay(intervalMs)
                if (stepSensor != null && lastSteps > 0) {
                    pipeline.offer(Event(
                        timestamp = Instant.now().toString(),
                        eventType = "android.sensor.steps",
                        rawData = JSONObject().apply {
                            put("cumulative_steps", lastSteps)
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
