package com.zendo.app.collectors

import android.bluetooth.BluetoothDevice
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.wifi.WifiManager
import com.zendo.app.data.Event
import org.json.JSONObject

class NetworkCollector(
    private val context: Context,
    private val pipeline: EventPipeline
) : EventCollector {
    override val name = "Network"

    private var lastWifiState: Int = -1

    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(ctx: Context, intent: Intent) {
            val event = when (intent.action) {
                WifiManager.WIFI_STATE_CHANGED_ACTION -> {
                    val state = intent.getIntExtra(WifiManager.EXTRA_WIFI_STATE, -1)
                    // Skip intermediate states (ENABLING=2, DISABLING=0, UNKNOWN=4)
                    // and suppress duplicate same-state broadcasts
                    when (state) {
                        WifiManager.WIFI_STATE_ENABLED -> {
                            if (state == lastWifiState) null
                            else {
                                lastWifiState = state
                                val wifi = context.applicationContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
                                val info = wifi?.connectionInfo
                                val ssid = info?.ssid?.removeSurrounding("\"") ?: ""
                                val bssid = info?.bssid ?: ""
                                Event.create(
                                    eventType = "android.network.wifi_connected",
                                    rawData = JSONObject().apply {
                                        put("ssid", ssid)
                                        put("bssid", bssid)
                                    }.toString()
                                )
                            }
                        }
                        WifiManager.WIFI_STATE_DISABLED -> {
                            if (state == lastWifiState) null
                            else {
                                lastWifiState = state
                                Event.create(
                                    eventType = "android.network.wifi_disconnected",
                                    rawData = JSONObject().apply {
                                        put("ssid", "")
                                    }.toString()
                                )
                            }
                        }
                        else -> null
                    }
                }
                BluetoothDevice.ACTION_ACL_CONNECTED -> {
                    val device = intent.getParcelableExtra<BluetoothDevice>(BluetoothDevice.EXTRA_DEVICE)
                    Event.create(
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
                    Event.create(
                        eventType = "android.network.bluetooth_disconnected",
                        rawData = JSONObject().apply {
                            put("device_name", device?.name ?: "unknown")
                        }.toString()
                    )
                }
                Intent.ACTION_HEADSET_PLUG -> {
                    val state = intent.getIntExtra("state", -1)
                    if (state == 1) {
                        Event.create(
                            eventType = "android.network.headphone_plug",
                            rawData = JSONObject().apply {
                                put("type", "headset")
                                put("has_mic", intent.getIntExtra("microphone", 0) == 1)
                            }.toString()
                        )
                    } else if (state == 0) {
                        Event.create(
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

}
