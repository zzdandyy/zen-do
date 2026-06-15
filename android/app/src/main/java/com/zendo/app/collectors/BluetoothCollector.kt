package com.zendo.app.collectors

import android.bluetooth.BluetoothAdapter
import android.bluetooth.le.BluetoothLeScanner
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.content.Context
import com.zendo.app.data.Event
import kotlinx.coroutines.*
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.util.concurrent.ConcurrentHashMap

class BluetoothCollector(
    private val context: Context,
    private val pipeline: EventPipeline,
    private val intervalMs: Long = 600_000L, // 10 minutes
    private val scanDurationMs: Long = 30_000L // 30 seconds
) : EventCollector {
    override val name = "Bluetooth"

    private val adapter = BluetoothAdapter.getDefaultAdapter()
    private var scanner: BluetoothLeScanner? = null
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val seenDevices = ConcurrentHashMap<String, ScanResult>()

    private val callback = object : ScanCallback() {
        override fun onScanResult(callbackType: Int, result: ScanResult) {
            seenDevices[result.device.address] = result
        }

        override fun onScanFailed(errorCode: Int) {
            seenDevices.clear()
        }
    }

    override fun start() {
        if (adapter == null || !adapter!!.isEnabled) return
        scanner = adapter!!.bluetoothLeScanner ?: return

        scope.launch {
            while (isActive) {
                scan()
                delay(intervalMs)
            }
        }
    }

    override fun stop() {
        scope.cancel()
        try { scanner?.stopScan(callback) } catch (_: Exception) {}
    }

    private suspend fun scan() {
        seenDevices.clear()
        val startMs = System.currentTimeMillis()
        try {
            scanner?.startScan(callback)
        } catch (e: SecurityException) {
            return
        }

        delay(scanDurationMs)
        try { scanner?.stopScan(callback) } catch (_: Exception) {}

        val devices = JSONArray()
        for ((_, result) in seenDevices) {
            val uuids = JSONArray()
            result.scanRecord?.serviceUuids?.forEach { uuids.put(it.uuid.toString()) }
            devices.put(JSONObject().apply {
                put("name", result.device.name ?: "unknown")
                put("address", result.device.address)
                put("type", if (result.device.type == android.bluetooth.BluetoothDevice.DEVICE_TYPE_LE) "ble" else "classic")
                put("rssi", result.rssi)
                put("tx_power", result.scanRecord?.txPowerLevel ?: 0)
                put("device_class", result.device.bluetoothClass?.deviceClass ?: 0)
                put("uuids", uuids)
            })
        }

        pipeline.offer(Event(
            timestamp = Instant.now().toString(),
            eventType = "android.bluetooth.scan",
            rawData = JSONObject().apply {
                put("scan_start_ms", startMs)
                put("scan_duration_ms", scanDurationMs)
                put("devices", devices)
                put("device_count", devices.length())
            }.toString()
        ))
    }
}
