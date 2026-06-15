package com.zendo.app.collectors

import com.zendo.app.data.Event
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant

/**
 * NFC events are received via the foreground Activity's onNewIntent().
 * This collector provides a static helper to build Event objects from NFC tag data.
 *
 * Call NfcCollector.handleTag(tag) from MainActivity to emit the event.
 */
object NfcCollector {
    @Volatile var pipeline: EventPipeline? = null

    fun handleTag(tag: android.nfc.Tag) {
        val p = pipeline ?: return
        val techList = JSONArray()
        tag.techList?.forEach { techList.put(it) }

        p.offer(Event(
            timestamp = Instant.now().toString(),
            eventType = "android.nfc.tag",
            rawData = JSONObject().apply {
                put("tag_id", bytesToHex(tag.id))
                put("technology", tag.techList?.firstOrNull() ?: "unknown")
                put("tech_list", techList)
                put("is_ndef", tag.techList?.any { it.contains("Ndef") } ?: false)
                put("ndef_records", JSONArray()) // NDEF parsing done at read time
                put("atqa", "")
                put("sak", 0)
                put("timestamp_ms", System.currentTimeMillis())
            }.toString()
        ))
    }

    private val HEX = "0123456789ABCDEF".toCharArray()
    private fun bytesToHex(bytes: ByteArray?): String {
        if (bytes == null) return ""
        val hex = CharArray(bytes.size * 2)
        for (i in bytes.indices) {
            val v = bytes[i].toInt() and 0xff
            hex[i * 2] = HEX[v shr 4]
            hex[i * 2 + 1] = HEX[v and 0x0f]
        }
        return String(hex)
    }
}
