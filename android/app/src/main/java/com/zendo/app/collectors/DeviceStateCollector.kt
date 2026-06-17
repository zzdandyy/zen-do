package com.zendo.app.collectors

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager
import com.zendo.app.data.Event
import org.json.JSONObject

class DeviceStateCollector(
    private val context: Context,
    private val pipeline: EventPipeline
) : EventCollector {
    override val name = "DeviceState"

    private var lastBatteryLevel: Float = -1f
    private var lastCharging: Boolean = false
    private var lastEmittedBatteryLevel: Float = -1f
    private var pendingScreenOn: Event? = null
    private var screenOnTime = 0L

    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(ctx: Context, intent: Intent) {
            val event = when (intent.action) {
                Intent.ACTION_BOOT_COMPLETED -> Event.create(
                    eventType = "android.device.boot",
                    rawData = JSONObject().put("boot_time_ms", System.currentTimeMillis()).toString()
                )
                Intent.ACTION_SHUTDOWN -> Event.create(
                    eventType = "android.device.shutdown",
                    rawData = "{}"
                )
                Intent.ACTION_SCREEN_ON -> {
                    // Buffer screen_on, emit only if not cancelled by quick screen_off
                    val ev = Event.create(eventType = "android.device.screen_on", rawData = "{}")
                    pendingScreenOn = ev
                    screenOnTime = System.currentTimeMillis()
                    null // don't emit yet
                }
                Intent.ACTION_SCREEN_OFF -> {
                    // If screen_off within 3 seconds of screen_on and no unlock → false touch
                    if (pendingScreenOn != null && (System.currentTimeMillis() - screenOnTime) < 3000) {
                        pendingScreenOn = null
                        null // suppress both events
                    } else {
                        pendingScreenOn?.let { pipeline.offer(it) }
                        pendingScreenOn = null
                        Event.create(eventType = "android.device.screen_off", rawData = "{}")
                    }
                }
                Intent.ACTION_USER_PRESENT -> {
                    // Unlock confirms real interaction — flush pending screen_on
                    pendingScreenOn?.let { pipeline.offer(it) }
                    pendingScreenOn = null
                    Event.create(eventType = "android.device.unlock", rawData = "{}")
                }
                Intent.ACTION_BATTERY_CHANGED -> {
                    val level = intent.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
                    val scale = intent.getIntExtra(BatteryManager.EXTRA_SCALE, -1)
                    val pct = if (scale > 0) level.toFloat() / scale else -1f
                    val plugged = intent.getIntExtra(BatteryManager.EXTRA_PLUGGED, -1)
                    val charging = plugged != 0

                    // Only emit on ≥10% level change or charging state change
                    val levelChangedEnough = lastEmittedBatteryLevel < 0f ||
                        kotlin.math.abs(pct - lastEmittedBatteryLevel) >= 0.10f
                    val chargingChanged = charging != lastCharging

                    lastBatteryLevel = pct
                    lastCharging = charging

                    if (!levelChangedEnough && !chargingChanged) {
                        null
                    } else {
                        lastEmittedBatteryLevel = pct

                        val temp = intent.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, -1) / 10f
                        Event.create(
                            eventType = "android.device.battery",
                            rawData = JSONObject().apply {
                                put("level", pct)
                                put("charging", charging)
                                put("charger_type", when (plugged) {
                                    BatteryManager.BATTERY_PLUGGED_AC -> "ac"
                                    BatteryManager.BATTERY_PLUGGED_USB -> "usb"
                                    BatteryManager.BATTERY_PLUGGED_WIRELESS -> "wireless"
                                    else -> "none"
                                })
                                put("temperature_celsius", temp)
                                put("health", "good")
                            }.toString()
                        )
                    }
                }
                Intent.ACTION_POWER_CONNECTED -> Event.create(
                    eventType = "android.device.power_connected",
                    rawData = "{}"
                )
                Intent.ACTION_POWER_DISCONNECTED -> Event.create(
                    eventType = "android.device.power_disconnected",
                    rawData = "{}"
                )
                else -> null
            }
            event?.let { pipeline.offer(it) }
        }
    }

    override fun start() {
        val filter = IntentFilter().apply {
            addAction(Intent.ACTION_BOOT_COMPLETED)
            addAction(Intent.ACTION_SHUTDOWN)
            addAction(Intent.ACTION_SCREEN_ON)
            addAction(Intent.ACTION_SCREEN_OFF)
            addAction(Intent.ACTION_USER_PRESENT)
            addAction(Intent.ACTION_BATTERY_CHANGED)
            addAction(Intent.ACTION_POWER_CONNECTED)
            addAction(Intent.ACTION_POWER_DISCONNECTED)
        }
        context.registerReceiver(receiver, filter)
    }

    override fun stop() {
        try { context.unregisterReceiver(receiver) } catch (_: Exception) {}
    }

}
