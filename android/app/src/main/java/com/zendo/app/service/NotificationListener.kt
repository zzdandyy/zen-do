package com.zendo.app.service

import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import android.util.Log
import com.zendo.app.collectors.EventPipeline
import com.zendo.app.data.Event
import org.json.JSONObject

class NotificationListener : NotificationListenerService() {
    override fun onNotificationPosted(sbn: StatusBarNotification) {
        if (pipeline == null) return
        val n = sbn.notification
        val extras = n.extras

        pipeline!!.offer(Event.create(
            eventType = "android.notification.posted",
            rawData = JSONObject().apply {
                put("package_name", sbn.packageName)
                put("app_name", try {
                    packageManager.getApplicationLabel(
                        packageManager.getApplicationInfo(sbn.packageName, 0)
                    ).toString()
                } catch (_: Exception) { sbn.packageName })
                put("category", sbn.notification.category ?: "other")
                put("title", extras.getString("android.title", "") ?: "")
                put("text", extras.getString("android.text", "") ?: "")
                put("summary", extras.getString("android.summaryText", "") ?: "")
                put("ticker", n.tickerText?.toString() ?: "")
                put("is_ongoing", sbn.isOngoing)
                put("is_clearable", sbn.isClearable)
                put("channel_id", sbn.notification.channelId ?: "")
                put("when_ms", sbn.postTime)
                put("actions", JSONObject.NULL)
            }.toString()
        ))
    }

    override fun onNotificationRemoved(sbn: StatusBarNotification) {
        if (pipeline == null) return
        pipeline!!.offer(Event.create(
            eventType = "android.notification.removed",
            rawData = JSONObject().apply {
                put("package_name", sbn.packageName)
                put("key", sbn.key)
            }.toString()
        ))
    }

    override fun onListenerConnected() {
        Log.i(TAG, "Listener connected")
    }

    override fun onListenerDisconnected() {
        Log.w(TAG, "Listener disconnected")
    }

    companion object {
        const val TAG = "NotificationListener"
        @Volatile var pipeline: EventPipeline? = null
    }
}
