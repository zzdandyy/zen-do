package com.zendo.app.collectors

import android.content.Context
import android.database.ContentObserver
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.provider.Telephony
import com.zendo.app.data.Event
import org.json.JSONObject
import java.time.Instant

class SmsCollector(
    private val context: Context,
    private val pipeline: EventPipeline
) : EventCollector {
    override val name = "SMS"

    private val observer = object : ContentObserver(Handler(Looper.getMainLooper())) {
        override fun onChange(selfChange: Boolean, uri: Uri?) {
            // Detect new SMS by checking the SMS content provider
            val cursor = context.contentResolver.query(
                Telephony.Sms.CONTENT_URI,
                arrayOf(
                    Telephony.Sms.TYPE,
                    Telephony.Sms.ADDRESS,
                    Telephony.Sms.BODY,
                    Telephony.Sms.DATE
                ),
                null, null,
                "date DESC LIMIT 1"
            ) ?: return

            if (cursor.moveToFirst()) {
                val typeIdx = cursor.getColumnIndex(Telephony.Sms.TYPE)
                val addrIdx = cursor.getColumnIndex(Telephony.Sms.ADDRESS)
                val bodyIdx = cursor.getColumnIndex(Telephony.Sms.BODY)
                val dateIdx = cursor.getColumnIndex(Telephony.Sms.DATE)

                val type = if (typeIdx >= 0) cursor.getInt(typeIdx) else -1
                val address = if (addrIdx >= 0) cursor.getString(addrIdx) ?: "" else ""
                val body = if (bodyIdx >= 0) cursor.getString(bodyIdx) ?: "" else ""
                val date = if (dateIdx >= 0) cursor.getLong(dateIdx) else 0L

                pipeline.offer(Event(
                    timestamp = Instant.now().toString(),
                    eventType = "android.telephony.sms",
                    rawData = JSONObject().apply {
                        put("type", if (type == Telephony.Sms.MESSAGE_TYPE_SENT) "sent" else "received")
                        put("address", address)
                        put("contact_name", "")
                        put("body", body)
                        put("date_ms", date)
                        put("is_contact", false)
                    }.toString()
                ))
            }
            cursor.close()
        }
    }

    override fun start() {
        context.contentResolver.registerContentObserver(
            Telephony.Sms.CONTENT_URI,
            true,
            observer
        )
    }

    override fun stop() {
        context.contentResolver.unregisterContentObserver(observer)
    }
}
