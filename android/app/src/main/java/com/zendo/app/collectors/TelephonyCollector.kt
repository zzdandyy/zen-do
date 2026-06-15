package com.zendo.app.collectors

import android.content.Context
import android.telephony.PhoneStateListener
import android.telephony.TelephonyManager
import android.provider.CallLog
import com.zendo.app.data.Event
import kotlinx.coroutines.*
import org.json.JSONObject
import java.time.Instant

class TelephonyCollector(
    private val context: Context,
    private val pipeline: EventPipeline
) : EventCollector {
    override val name = "Telephony"

    private val tm = context.getSystemService(Context.TELEPHONY_SERVICE) as TelephonyManager
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var callStart = 0L
    private var callNumber = ""
    private var callType = ""

    private val listener = object : PhoneStateListener() {
        override fun onCallStateChanged(state: Int, phoneNumber: String?) {
            when (state) {
                TelephonyManager.CALL_STATE_RINGING -> {
                    callStart = System.currentTimeMillis()
                    callNumber = phoneNumber ?: ""
                    callType = "incoming"
                }
                TelephonyManager.CALL_STATE_OFFHOOK -> {
                    if (callType.isEmpty()) {
                        callStart = System.currentTimeMillis()
                        callNumber = phoneNumber ?: ""
                        callType = "outgoing"
                    }
                }
                TelephonyManager.CALL_STATE_IDLE -> {
                    if (callType.isNotEmpty()) {
                        val endTime = System.currentTimeMillis()
                        val duration = (endTime - callStart) / 1000
                        emitCall(callType, callNumber, duration, callStart)
                        callType = ""
                        callNumber = ""
                    }
                }
            }
        }
    }

    override fun start() {
        tm.listen(listener, PhoneStateListener.LISTEN_CALL_STATE)
    }

    override fun stop() {
        tm.listen(listener, PhoneStateListener.LISTEN_NONE)
        scope.cancel()
    }

    private fun emitCall(type: String, number: String, durationSec: Long, ringStartMs: Long) {
        val isMissed = type == "incoming" && durationSec == 0L
        scope.launch {
            pipeline.offer(Event(
                timestamp = Instant.now().toString(),
                eventType = "android.telephony.call",
                rawData = JSONObject().apply {
                    put("type", if (isMissed) "missed" else type)
                    put("number", number)
                    put("contact_name", "")
                    put("duration_s", durationSec)
                    put("ring_start_ms", ringStartMs)
                    put("answer_time_ms", if (isMissed) 0 else ringStartMs)
                    put("end_time_ms", ringStartMs + durationSec * 1000)
                    put("is_contact", false)
                }.toString()
            ))
        }
    }
}
