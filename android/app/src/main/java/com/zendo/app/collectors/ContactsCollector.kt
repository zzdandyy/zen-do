package com.zendo.app.collectors

import android.content.Context
import android.database.ContentObserver
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.provider.ContactsContract
import com.zendo.app.data.Event
import org.json.JSONObject

class ContactsCollector(
    private val context: Context,
    private val pipeline: EventPipeline
) : EventCollector {
    override val name = "Contacts"

    private val observer = object : ContentObserver(Handler(Looper.getMainLooper())) {
        override fun onChange(selfChange: Boolean, uri: Uri?) {
            pipeline.offer(Event.create(
                eventType = "android.contacts.changed",
                rawData = JSONObject().put("uri", uri?.toString() ?: "").toString()
            ))
        }
    }

    override fun start() {
        try {
            context.contentResolver.registerContentObserver(
                ContactsContract.Contacts.CONTENT_URI,
                true,
                observer
            )
        } catch (_: SecurityException) {}
    }

    override fun stop() {
        try { context.contentResolver.unregisterContentObserver(observer) } catch (_: Exception) {}
    }
}
