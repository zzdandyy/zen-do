package com.zendo.app.collectors

import android.content.ClipboardManager
import android.content.Context
import com.zendo.app.data.Event
import kotlinx.coroutines.*
import org.json.JSONObject

class ClipboardCollector(
    private val context: Context,
    private val pipeline: EventPipeline,
    private val intervalMs: Long = 10_000L
) : EventCollector {
    override val name = "Clipboard"

    private val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var lastText: String? = null

    override fun start() {
        scope.launch {
            while (isActive) {
                try {
                    val clip = clipboard.primaryClip
                    val item = clip?.getItemAt(0)
                    val text = item?.text?.toString()
                    if (text != null && text.isNotBlank() && text != lastText) {
                        lastText = text
                        pipeline.offer(Event.create(
                            eventType = "android.clipboard.copy",
                            rawData = JSONObject().apply {
                                put("length", text.length)
                                put("text_preview", text.take(200))
                            }.toString()
                        ))
                    }
                } catch (_: Exception) {}
                delay(intervalMs)
            }
        }
    }

    override fun stop() {
        scope.cancel()
    }
}
