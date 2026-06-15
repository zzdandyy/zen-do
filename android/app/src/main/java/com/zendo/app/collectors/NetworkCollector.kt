package com.zendo.app.collectors

import android.bluetooth.BluetoothDevice
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.wifi.WifiManager
import com.zendo.app.data.Event
import org.json.JSONObject
import java.time.Instant

class NetworkCollector(
    private val context: Context,
    private val pipeline: EventPipeline
) : EventCollector {
    override val name = "Network"

    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(ctx: Context, intent: Intent) {
            val event = when (intent.action) {
                WifiManager.WIFI_STATE_CHANGED_ACTION -> {
                    val state = intent.getIntExtra(WifiManager.EXTRA_WIFI_STATE, -1)
                    when (state) {
                        WifiManager.WIFI_STATE_ENABLED -> Event(
                            timestamp = now(),
                            eventType = "android.network.wifi_connected",
                            rawData = JSONObject().put("ssid", "").put("bssid", "").toString()
                        )
                        WifiManager.WIFI_STATE_DISABLED -> Event(
                            timestamp = now(),
                            eventType = "android.network.wifi_disconnected",
                            rawData = "{}"
                        )
                        else -> null
                    }
                }
                BluetoothDevice.ACTION_ACL_CONNECTED -> {
                    val device = intent.getParcelableExtra<BluetoothDevice>(BluetoothDevice.EXTRA_DEVICE)
                    Event(
                        timestamp = now(),
                        eventType = "android.network.bluetooth_connected",
                        rawData = JSONObject().apply {
                            put("device_name", device?.name ?: "unknown")
                            put("device_type", "other")
                            put("device_mac", device?.address ?: "")
                        }.toString()
                    )
                }
                BluetoothDevice.ACTION_ACL_DISCONNECTED -> {
                    val device = intent.getParcelableExtra<BluetoothDevice>(BluetoothDevice.EXTRA_DEVICE)
                    Event(
                        timestamp = now(),
                        eventType = "android.network.bluetooth_disconnected",
                        rawData = JSONObject().apply {
                            put("device_name", device?.name ?: "unknown")
                        }.toString()
                    )
                }
                Intent.ACTION_HEADSET_PLUG -> {
                    val state = intent.getIntExtra("state", -1)
                    if (state == 1) {
                        Event(
                            timestamp = now(),
                            eventType = "android.network.headphone_plug",
                            rawData = JSONObject().apply {
                                put("type", "headset")
                                put("has_mic", intent.getIntExtra("microphone", 0) == 1)
                            }.toString()
                        )
                    } else if (state == 0) {
                        Event(
                            timestamp = now(),
                            eventType = "android.network.headphone_unplug",
                            rawData = JSONObject().apply {
                                put("type", "headset")
                                put("has_mic", false)
                            }.toString()
                        )
                    } else null
                }
                else -> null
            }
            event?.let { pipeline.offer(it) }
        }
    }

    override fun start() {
        val filter = IntentFilter().apply {
            addAction(WifiManager.WIFI_STATE_CHANGED_ACTION)
            addAction(BluetoothDevice.ACTION_ACL_CONNECTED)
            addAction(BluetoothDevice.ACTION_ACL_DISCONNECTED)
            addAction(Intent.ACTION_HEADSET_PLUG)
        }
        context.registerReceiver(receiver, filter)
    }

    override fun stop() {
        try { context.unregisterReceiver(receiver) } catch (_: Exception) {}
    }

    private fun now() = Instant.now().toString()
}
