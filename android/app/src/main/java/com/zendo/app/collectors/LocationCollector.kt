package com.zendo.app.collectors

import android.content.Context
import android.location.Location
import android.os.Looper
import com.google.android.gms.location.*
import com.zendo.app.data.Event
import org.json.JSONObject
import java.time.Instant

class LocationCollector(
    private val context: Context,
    private val pipeline: EventPipeline
) : EventCollector {
    override val name = "Location"

    private val client = LocationServices.getFusedLocationProviderClient(context)

    private val callback = object : LocationCallback() {
        override fun onLocationResult(result: LocationResult) {
            val loc = result.lastLocation ?: return
            pipeline.offer(Event(
                timestamp = Instant.now().toString(),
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
    }

    override fun start() {
        val request = LocationRequest.Builder(Priority.PRIORITY_BALANCED_POWER_ACCURACY, 120_000)
            .setMinUpdateIntervalMillis(60_000)
            .setMaxUpdateDelayMillis(300_000)
            .build()
        try {
            client.requestLocationUpdates(request, callback, Looper.getMainLooper())
        } catch (e: SecurityException) {
            // permission not granted
        }
    }

    override fun stop() {
        client.removeLocationUpdates(callback)
    }
}
