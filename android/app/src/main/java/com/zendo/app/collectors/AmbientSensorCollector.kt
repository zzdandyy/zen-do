package com.zendo.app.collectors

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import com.zendo.app.data.Event
import org.json.JSONObject

class AmbientSensorCollector(
    private val context: Context,
    private val pipeline: EventPipeline,
    private val intervalMs: Long = 300_000L // 5 minutes
) : EventCollector {
    override val name = "AmbientSensors"

    private val sensorManager = context.getSystemService(Context.SENSOR_SERVICE) as SensorManager
    private val lightSensor = sensorManager.getDefaultSensor(Sensor.TYPE_LIGHT)
    private val pressureSensor = sensorManager.getDefaultSensor(Sensor.TYPE_PRESSURE)
    private var lastLight = 0f
    private var lastPressure = 0f

    private val listener = object : SensorEventListener {
        override fun onSensorChanged(event: SensorEvent) {
            when (event.sensor.type) {
                Sensor.TYPE_LIGHT -> lastLight = event.values[0]
                Sensor.TYPE_PRESSURE -> lastPressure = event.values[0]
            }
        }

        override fun onAccuracyChanged(sensor: Sensor, accuracy: Int) {}
    }

    override fun start() {
        lightSensor?.let { sensorManager.registerListener(listener, it, SensorManager.SENSOR_DELAY_NORMAL) }
        pressureSensor?.let { sensorManager.registerListener(listener, it, SensorManager.SENSOR_DELAY_NORMAL) }

        if (lightSensor != null || pressureSensor != null) {
            // Periodic snapshot
            Thread {
                while (true) {
                    try {
                        Thread.sleep(intervalMs)
                        if (lastLight > 0f || lastPressure > 0f) {
                            pipeline.offer(Event.create(
                                eventType = "android.sensor.ambient",
                                rawData = JSONObject().apply {
                                    if (lightSensor != null) put("light_lux", lastLight)
                                    if (pressureSensor != null) put("pressure_hpa", lastPressure)
                                }.toString()
                            ))
                            lastLight = 0f
                            lastPressure = 0f
                        }
                    } catch (_: InterruptedException) { break }
                }
            }.start()
        }
    }

    override fun stop() {
        sensorManager.unregisterListener(listener)
    }
}
