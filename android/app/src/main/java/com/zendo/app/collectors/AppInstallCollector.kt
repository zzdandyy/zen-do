package com.zendo.app.collectors

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import com.zendo.app.data.Event
import org.json.JSONObject

class AppInstallCollector(
    private val context: Context,
    private val pipeline: EventPipeline
) : EventCollector {
    override val name = "AppInstall"

    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(ctx: Context, intent: Intent) {
            val pkg = intent.data?.schemeSpecificPart ?: return
            val replacing = intent.getBooleanExtra(Intent.EXTRA_REPLACING, false)

            val eventType = when (intent.action) {
                Intent.ACTION_PACKAGE_ADDED ->
                    if (replacing) "android.app.updated" else "android.app.installed"
                Intent.ACTION_PACKAGE_REMOVED ->
                    if (replacing) "android.app.updated" else "android.app.removed"
                else -> return
            }

            pipeline.offer(Event.create(
                eventType = eventType,
                rawData = JSONObject().apply {
                    put("package_name", pkg)
                    put("app_name", "")
                }.toString()
            ))
        }
    }

    override fun start() {
        val filter = IntentFilter().apply {
            addAction(Intent.ACTION_PACKAGE_ADDED)
            addAction(Intent.ACTION_PACKAGE_REMOVED)
            addDataScheme("package")
        }
        context.registerReceiver(receiver, filter)
    }

    override fun stop() {
        try { context.unregisterReceiver(receiver) } catch (_: Exception) {}
    }
}
