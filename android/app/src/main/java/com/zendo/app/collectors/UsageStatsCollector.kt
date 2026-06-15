package com.zendo.app.collectors

import android.app.usage.UsageStatsManager
import android.content.Context
import com.zendo.app.data.Event
import kotlinx.coroutines.*
import org.json.JSONObject
import java.time.Instant

class UsageStatsCollector(
    private val context: Context,
    private val pipeline: EventPipeline,
    private val intervalMs: Long = 30_000L // 30 seconds
) : EventCollector {
    override val name = "UsageStats"

    private val usageStatsManager = context.getSystemService(Context.USAGE_STATS_SERVICE) as UsageStatsManager
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var lastPackage: String? = null
    private var lastSwitchTime = System.currentTimeMillis()

    override fun start() {
        scope.launch {
            while (isActive) {
                detectForegroundApp()
                delay(intervalMs)
            }
        }
    }

    override fun stop() {
        scope.cancel()
    }

    private fun detectForegroundApp() {
        val endTime = System.currentTimeMillis()
        val beginTime = endTime - intervalMs

        val stats = try {
            usageStatsManager.queryUsageStats(
                UsageStatsManager.INTERVAL_DAILY,
                beginTime,
                endTime
            )
        } catch (e: Exception) {
            return
        }

        val top = stats.maxByOrNull { it.lastTimeUsed } ?: return
        val currentPkg = top.packageName

        if (currentPkg != lastPackage && lastPackage != null) {
            val duration = System.currentTimeMillis() - lastSwitchTime
            if (duration > 2000) {
                pipeline.offer(Event(
                    timestamp = Instant.now().toString(),
                    eventType = "android.usage.foreground",
                    rawData = JSONObject().apply {
                        put("package_name", currentPkg)
                        put("app_name", "")
                        put("category", "")
                        put("previous_package", lastPackage)
                        put("previous_duration_s", duration / 1000.0)
                    }.toString()
                ))
            }
        }

        if (currentPkg != lastPackage) {
            lastPackage = currentPkg
            lastSwitchTime = System.currentTimeMillis()
        }
    }
}
