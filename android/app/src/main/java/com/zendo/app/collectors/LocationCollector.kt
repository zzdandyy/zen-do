package com.zendo.app.collectors

import android.content.Context
import android.location.Location
import android.os.Handler
import android.os.Looper
import com.google.android.gms.location.*
import com.zendo.app.data.Event
import org.json.JSONObject

class LocationCollector(
    private val context: Context,
    private val pipeline: EventPipeline
) : EventCollector {
    override val name = "Location"

    private val client = LocationServices.getFusedLocationProviderClient(context)
    private val handler = Handler(Looper.getMainLooper())
    private var running = false

    private val callback = object : LocationCallback() {
        override fun onLocationResult(result: LocationResult) {
            val loc = result.lastLocation ?: return
            emitLocation(loc)
        }
    }

    private fun emitLocation(loc: Location) {
        pipeline.offer(Event.create(
            eventType = "android.location.position",
            rawData = JSONObject().apply {
                put("lat", loc.latitude)
                put("lng", loc.longitude)
                put("accuracy_m", loc.accuracy.toDouble())
                put("altitude_m", if (loc.hasAltitude()) loc.altitude else 0.0)
                put("speed_mps", if (loc.hasSpeed()) loc.speed.toDouble() else 0.0)
                put("bearing", if (loc.hasBearing()) loc.bearing.toDouble() else 0.0)
                put("provider", loc.provider ?: "unknown")
                put("is_moving", loc.hasSpeed() && loc.speed > 1.0)
            }.toString()
        ))
    }

    private val fallbackRunnable = object : Runnable {
        override fun run() {
            if (!running) return
            try {
                client.lastLocation.addOnSuccessListener { loc ->
                    if (loc != null) emitLocation(loc)
                }
            } catch (_: SecurityException) {}
            handler.postDelayed(this, 600_000L) // every 10 minutes
        }
    }

    override fun start() {
        running = true
        val request = LocationRequest.Builder(Priority.PRIORITY_HIGH_ACCURACY, 60_000)
            .setMinUpdateIntervalMillis(30_000)
            .setMaxUpdateDelayMillis(120_000)
            .build()
        try {
            client.requestLocationUpdates(request, callback, Looper.getMainLooper())
        } catch (e: SecurityException) {
            // permission not granted
        }
        // Fallback: poll last known location every 10 min even when stationary
        handler.postDelayed(fallbackRunnable, 600_000L)
    }

    override fun stop() {
        running = false
        handler.removeCallbacks(fallbackRunnable)
        client.removeLocationUpdates(callback)
    }
}
