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

    override fun start() {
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
        val intent = Intent(context, ActivityReceiver::class.java).apply {
            action = ACTION_ACTIVITY_RECEIVED
        }
        // Pass pipeline reference through companion for the static receiver
        ActivityReceiver.pipeline = pipeline

        val pendingIntent = PendingIntent.getBroadcast(
            context,
            0,
            intent,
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
        ActivityReceiver.pipeline = null
    }

    companion object {
        const val ACTION_ACTIVITY_RECEIVED = "com.zendo.app.ACTIVITY_UPDATED"
    }
}

class ActivityReceiver : BroadcastReceiver() {
    companion object {
        var pipeline: EventPipeline? = null
        private var lastActivity: String? = null
        private var lastActivityTime = 0L
    }

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != ActivityCollector.ACTION_ACTIVITY_RECEIVED) return
        val result = ActivityTransitionResult.extractResult(intent) ?: return
        val p = pipeline ?: return
        for (event in result.transitionEvents) {
            val type = activityName(event.activityType)
            val now = System.currentTimeMillis()
            val durationMs = if (lastActivity == type) now - lastActivityTime else 0

            p.offer(Event.create(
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

internal fun activityName(type: Int): String = when (type) {
    DetectedActivity.STILL -> "still"
    DetectedActivity.WALKING -> "walking"
    DetectedActivity.RUNNING -> "running"
    DetectedActivity.ON_BICYCLE -> "cycling"
    DetectedActivity.IN_VEHICLE -> "in_vehicle"
    DetectedActivity.TILTING -> "tilting"
    else -> "unknown"
}
