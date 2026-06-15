package com.zendo.app.collectors

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import com.google.android.gms.location.ActivityRecognition
import com.google.android.gms.location.ActivityRecognitionResult
import com.google.android.gms.location.ActivityTransition
import com.google.android.gms.location.ActivityTransitionRequest
import com.google.android.gms.location.ActivityTransitionResult
import com.google.android.gms.location.DetectedActivity
import com.zendo.app.data.Event
import org.json.JSONObject

class ActivityCollector(
    private val context: Context,
    private val pipeline: EventPipeline
) : EventCollector {
    override val name = "Activity"

    private var lastActivity: String? = null
    private var lastActivityTime = 0L

    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(ctx: Context, intent: Intent) {
            if (intent.action != ACTION_ACTIVITY_RECEIVED) return
            val result = ActivityTransitionResult.extractResult(intent) ?: return
            for (event in result.transitionEvents) {
                val type = activityName(event.activityType)
                val now = System.currentTimeMillis()
                val durationMs = if (lastActivity == type) now - lastActivityTime else 0

                pipeline.offer(Event.create(
                    eventType = "android.sensor.activity",
                    rawData = JSONObject().apply {
                        put("type", type)
                        put("confidence", event.transitionType)
                        put("duration_since_last_s", durationMs / 1000.0)
                    }.toString()
                ))

                lastActivity = type
                lastActivityTime = now
            }
        }
    }

    override fun start() {
        context.registerReceiver(receiver, IntentFilter(ACTION_ACTIVITY_RECEIVED), Context.RECEIVER_NOT_EXPORTED)

        val transitions = listOf(
            ActivityTransition.Builder()
                .setActivityType(DetectedActivity.STILL)
                .setActivityTransition(ActivityTransition.ACTIVITY_TRANSITION_ENTER)
                .build(),
            ActivityTransition.Builder()
                .setActivityType(DetectedActivity.WALKING)
                .setActivityTransition(ActivityTransition.ACTIVITY_TRANSITION_ENTER)
                .build(),
            ActivityTransition.Builder()
                .setActivityType(DetectedActivity.RUNNING)
                .setActivityTransition(ActivityTransition.ACTIVITY_TRANSITION_ENTER)
                .build(),
            ActivityTransition.Builder()
                .setActivityType(DetectedActivity.ON_BICYCLE)
                .setActivityTransition(ActivityTransition.ACTIVITY_TRANSITION_ENTER)
                .build(),
            ActivityTransition.Builder()
                .setActivityType(DetectedActivity.IN_VEHICLE)
                .setActivityTransition(ActivityTransition.ACTIVITY_TRANSITION_ENTER)
                .build(),
        )

        val request = ActivityTransitionRequest(transitions)
        val pendingIntent = PendingIntent.getBroadcast(
            context,
            0,
            Intent(context, ActivityReceiver::class.java).apply { action = ACTION_ACTIVITY_RECEIVED },
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )

        try {
            ActivityRecognition.getClient(context).requestActivityTransitionUpdates(request, pendingIntent)
        } catch (e: Exception) {
            // Play Services not available
        }
    }

    override fun stop() {
        try {
            val pendingIntent = PendingIntent.getBroadcast(
                context,
                0,
                Intent(context, ActivityReceiver::class.java),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
            )
            ActivityRecognition.getClient(context).removeActivityTransitionUpdates(pendingIntent)
        } catch (_: Exception) {}
        try { context.unregisterReceiver(receiver) } catch (_: Exception) {}
    }

    companion object {
        const val ACTION_ACTIVITY_RECEIVED = "com.zendo.app.ACTIVITY_UPDATED"
    }
}

class ActivityReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        // Handled by the collector's own receiver.
        // This class exists only for the PendingIntent in AndroidManifest.
    }
}

internal fun activityName(type: Int): String = when (type) {
    DetectedActivity.STILL -> "still"
    DetectedActivity.WALKING -> "walking"
    DetectedActivity.RUNNING -> "running"
    DetectedActivity.ON_BICYCLE -> "cycling"
    DetectedActivity.IN_VEHICLE -> "in_vehicle"
    DetectedActivity.TILTING -> "tilting"
    else -> "unknown"
}
