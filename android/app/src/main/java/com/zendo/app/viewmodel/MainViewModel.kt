package com.zendo.app.viewmodel

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.zendo.app.config.AppConfig
import com.zendo.app.data.Event
import com.zendo.app.data.EventRepository
import com.zendo.app.ui.screens.HomeStats
import com.zendo.app.ui.screens.RawEventItem
import com.zendo.app.ui.screens.Insight
import com.zendo.app.ui.screens.TimelineBlock
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.time.LocalDate

class MainViewModel(application: Application) : AndroidViewModel(application) {
    enum class ViewMode { TIMELINE, SUMMARY }

    val repository = EventRepository(application, AppConfig.USER_ID)

    private val _currentDate = MutableStateFlow(LocalDate.now())
    val currentDate: StateFlow<LocalDate> = _currentDate

    private val _events = MutableStateFlow<List<Event>>(emptyList())
    val events: StateFlow<List<Event>> = _events

    private val _connected = MutableStateFlow(false)
    val connected: StateFlow<Boolean> = _connected

    private val _voiceActive = MutableStateFlow(false)
    val voiceActive: StateFlow<Boolean> = _voiceActive

    private val _viewMode = MutableStateFlow(ViewMode.TIMELINE)
    val viewMode: StateFlow<ViewMode> = _viewMode

    private val _summary = MutableStateFlow("")
    val summary: StateFlow<String> = _summary

    fun toggleView() {
        _viewMode.value = if (_viewMode.value == ViewMode.TIMELINE) ViewMode.SUMMARY else ViewMode.TIMELINE
    }

    // Home screen state
    private val _homeStats = MutableStateFlow<HomeStats?>(null)
    val homeStats: StateFlow<HomeStats?> = _homeStats

    private val _insights = MutableStateFlow<List<Insight>>(emptyList())
    val insights: StateFlow<List<Insight>> = _insights

    private val _aiSummary = MutableStateFlow("")
    val aiSummary: StateFlow<String> = _aiSummary

    private val _homeEvents = MutableStateFlow<List<TimelineBlock>>(emptyList())
    val homeEvents: StateFlow<List<TimelineBlock>> = _homeEvents

    private val _summaryMarkdown = MutableStateFlow<String?>(null)
    val summaryMarkdown: StateFlow<String?> = _summaryMarkdown

    private val _summaryLoading = MutableStateFlow(false)
    val summaryLoading: StateFlow<Boolean> = _summaryLoading

    init {
        loadDay(LocalDate.now())
        loadHome()
    }

    private fun restApiUrl(): String {
        val url = AppConfig.SERVER_URL
            .replace("ws://", "http://")
            .replace("wss://", "https://")
        return if (url.contains("yuyuyu.uno")) "https://yuyuyu.uno/zen-do/api"
        else url
    }

    fun loadDay(date: LocalDate) {
        _currentDate.value = date
        viewModelScope.launch {
            repository.loadDay(date)
            _events.value = repository.events.value
        }
    }

    fun loadHome() {
        viewModelScope.launch {
            try {
                val baseUrl = restApiUrl()
                val statsJson = withContext(Dispatchers.IO) {
                    fetchJson("$baseUrl/stats/default?period=today&with_insights=true&date=${_currentDate.value}")
                }
                if (statsJson != null) {
                    val stats = statsJson.getJSONObject("stats")
                    _homeStats.value = HomeStats(
                        steps = stats.optInt("steps", 0),
                        codingMinutes = stats.optDouble("coding_minutes", 0.0),
                        totalSpent = stats.optDouble("total_spent", 0.0),
                        screenMinutes = stats.optDouble("screen_minutes", 0.0),
                        notificationCount = stats.optInt("notification_count", 0),
                        sleepHours = stats.optDouble("sleep_hours", 0.0),
                        gitCommits = stats.optInt("git_commits", 0),
                        avgBatteryTemp = if (stats.has("avg_battery_temp")) stats.optDouble("avg_battery_temp") else null,
                        date = stats.optString("date", ""),
                    )
                    val insArr = statsJson.optJSONArray("insights")
                    if (insArr != null) {
                        val list = mutableListOf<Insight>()
                        for (i in 0 until insArr.length()) {
                            val obj = insArr.getJSONObject(i)
                            list.add(Insight(
                                type = obj.optString("type", ""),
                                level = obj.optString("level", ""),
                                title = obj.optString("title", ""),
                                detail = obj.optString("detail", ""),
                                suggestion = obj.optString("suggestion", null),
                            ))
                        }
                        _insights.value = list
                    }
                }

                // Fetch events for today to build activity timeline
                val dateStr = _currentDate.value.toString()
                val eventsJson = withContext(Dispatchers.IO) {
                    fetchJson("$baseUrl/events/default?limit=300")
                }
                _homeEvents.value = buildTimeline(eventsJson, dateStr)
            } catch (e: Exception) {
                // Stats not available — ignore
            }
        }
    }

    fun setVoiceActive(active: Boolean) { _voiceActive.value = active }
    fun setConnected(c: Boolean) { _connected.value = c }

    fun generateSummary() {
        viewModelScope.launch {
            _summaryLoading.value = true
            try {
                val baseUrl = restApiUrl()
                withContext(Dispatchers.IO) {
                    postJson("$baseUrl/summary/default/${_currentDate.value}", "{}")
                }
                // After generation, load the result
                loadSummary()
            } catch (_: Exception) {
                _summaryLoading.value = false
            }
        }
    }

    fun loadSummary() {
        viewModelScope.launch {
            _summaryLoading.value = true
            try {
                val baseUrl = restApiUrl()
                val result = withContext(Dispatchers.IO) {
                    fetchJson("$baseUrl/summary/default/${_currentDate.value}")
                }
                if (result != null) {
                    val summary = result.optString("summary", "")
                    if (summary.isNotBlank()) {
                        _summaryMarkdown.value = summary
                        val paras = summary.split("\n\n")
                            .filter { it.isNotBlank() && !it.startsWith("#") }
                        val excerpt = paras.take(2).joinToString("\n\n")
                        _aiSummary.value = if (excerpt.length > 300) excerpt.take(300) + "..." else excerpt
                    }
                }
            } catch (_: Exception) { }
            _summaryLoading.value = false
        }
    }

    private fun postJson(urlStr: String, body: String) {
        try {
            val conn = URL(urlStr).openConnection() as HttpURLConnection
            conn.connectTimeout = 10000
            conn.readTimeout = 30000
            conn.requestMethod = "POST"
            conn.doOutput = true
            conn.setRequestProperty("Content-Type", "application/json")
            conn.outputStream.use { it.write(body.toByteArray()) }
            conn.inputStream.use { it.readBytes() }
        } catch (_: Exception) { }
    }

    private fun fetchJson(urlStr: String): JSONObject? {
        try {
            val conn = URL(urlStr).openConnection() as HttpURLConnection
            conn.connectTimeout = 10000
            conn.readTimeout = 10000
            conn.requestMethod = "GET"
            if (conn.responseCode != 200) return null
            val text = conn.inputStream.bufferedReader().use { it.readText() }
            return JSONObject(text)
        } catch (_: Exception) {
            return null
        }
    }

    private fun buildTimeline(eventsJson: JSONObject?, dateStr: String): List<TimelineBlock> {
        val evts = eventsJson?.optJSONArray("events") ?: return emptyList()
        val intervals = mutableMapOf<String, String>() // hour -> summary text
        val regular = mutableListOf<JSONObject>()

        for (i in 0 until evts.length()) {
            val e = evts.getJSONObject(i)
            val ts = e.optString("timestamp", "")
            if (!ts.startsWith(dateStr)) continue

            val et = e.optString("event_type", "")
            val rawStr = e.optString("raw_data", "{}")

            if (et == "ai.summary.daily") {
                // Extract daily summary for AI card
                try {
                    val raw = JSONObject(rawStr)
                    val summary = raw.optString("summary", "")
                    if (summary.isNotBlank() && _aiSummary.value.isBlank()) {
                        _summaryMarkdown.value = summary
                        val paras = summary.split("\n\n")
                            .filter { it.isNotBlank() && !it.startsWith("#") }
                        val excerpt = paras.take(2).joinToString("\n\n")
                        _aiSummary.value = if (excerpt.length > 300) excerpt.take(300) + "..." else excerpt
                    }
                } catch (_: Exception) {}
                continue
            }

            if (et == "ai.summary.interval") {
                try {
                    val raw = JSONObject(rawStr)
                    val ws = raw.optString("window_start", "")
                    val summary = raw.optString("summary", "")
                    if (ws.isNotBlank() && summary.isNotBlank()) {
                        val h = utcToBeijingHour(ws)
                        intervals[h] = summary
                    }
                } catch (_: Exception) {}
                continue
            }

            // Skip other summary types
            if (et.startsWith("ai.summary.")) continue

            regular.add(e)
        }

        // Group regular events by UTC+8 hour
        val byHour = linkedMapOf<String, MutableList<JSONObject>>()
        for (e in regular) {
            val ts = e.optString("timestamp", "")
            val h = utcToBeijingHour(ts)
            byHour.getOrPut(h) { mutableListOf() }.add(e)
        }

        // Build timeline blocks
        return byHour.map { (hour, hourEvents) ->
            val summary = intervals[hour]
            val hasSummaryWithSameHour = intervals.containsKey(hour)
            val rawItems = hourEvents.map { formatRawEvent(it) }
            TimelineBlock(
                hour = hour,
                summary = summary,
                rawEvents = rawItems,
            )
        }
    }

    private fun utcToBeijingHour(ts: String): String {
        return try {
            val instant = java.time.Instant.parse(ts)
            val beijing = instant.atZone(java.time.ZoneOffset.ofHours(8))
            String.format("%02d", beijing.hour)
        } catch (_: Exception) { "—" }
    }

    private fun formatRawEvent(e: JSONObject): RawEventItem {
        val ts = e.optString("timestamp", "")
        val et = e.optString("event_type", "")
        val rawStr = e.optString("raw_data", "{}")
        val raw = try { JSONObject(rawStr) } catch (_: Exception) { JSONObject() }

        val time = try {
            val instant = java.time.Instant.parse(ts)
            val beijing = instant.atZone(java.time.ZoneOffset.ofHours(8))
            String.format("%02d:%02d", beijing.hour, beijing.minute)
        } catch (_: Exception) { "" }

        val icon = ICONS[et] ?: "•"
        val title = formatTitle(et, raw)

        return RawEventItem(icon = icon, title = title, time = time)
    }

    private fun formatTitle(et: String, r: JSONObject): String {
        fun s(key: String): String = r.optString(key, "")
        return when (et) {
            "desktop.git.commit" -> s("message").take(80).ifBlank { "commit" }
            "desktop.shell.command" -> "> " + (s("cmd").take(80))
            "desktop.file.edit" -> "编辑了 ${r.optInt("count", r.optJSONArray("files")?.length() ?: 0)} 个文件"
            "desktop.app.foreground" -> "${s("app_name")}${if (s("window_title").isNotBlank()) " — ${s("window_title").take(40)}" else ""}"
            "desktop.browser.visit" -> (s("title").take(60)).ifBlank { s("url").take(60) }
            "desktop.system.stats" -> "CPU ${s("cpu_percent")}% 内存 ${s("memory_percent")}%"
            "desktop.network.wifi_connected" -> "WiFi: ${s("ssid")}"
            "desktop.network.wifi_disconnected" -> "WiFi 断开"
            "desktop.bluetooth.devices" -> "${r.optInt("device_count", 0)} 个蓝牙设备"
            "desktop.usb.devices" -> "${r.optInt("device_count", 0)} 个USB设备"
            "desktop.media.playback" -> "${s("source")}: ${s("title")} — ${s("artist")}"
            "desktop.system.lock" -> "锁屏"
            "desktop.system.unlock" -> "解锁"
            "desktop.clipboard.copy" -> "复制了 ${r.optInt("length", 0)} 字"
            "desktop.browser.idle" -> "浏览器 ${mapOf("active" to "活跃", "idle" to "空闲", "locked" to "锁屏")[s("state")] ?: s("state")}"
            "android.usage.foreground" -> s("app_name").ifBlank { s("package_name") }
            "android.notification.posted" -> "${s("app_name").ifBlank { s("package_name") }}: ${(s("title") + s("text")).take(50)}"
            "android.telephony.call" -> "${s("type")} ${s("contact_name").ifBlank { s("number") }}"
            "android.telephony.sms" -> "短信 ${s("address")}: ${s("body").take(40)}"
            "android.media.playback" -> s("title")
            "android.media.screenshot" -> "截图 ${s("file_name")}"
            "android.media.camera_photo" -> "拍照 ${s("file_name")}"
            "android.sensor.steps" -> "${r.optInt("cumulative_steps", 0)} 步"
            "android.sensor.ambient" -> {
                val lux = s("light_lux"); val p = s("pressure_hpa")
                listOfNotNull(if (lux.isNotBlank()) "${lux}lux" else null, if (p.isNotBlank()) "${p}hPa" else null).joinToString(", ").ifBlank { "环境" }
            }
            "android.location.position" -> {
                val lat = r.optDouble("lat", Double.NaN)
                if (!lat.isNaN()) "(${"%.2f".format(lat)}, ${"%.2f".format(r.optDouble("lng", 0.0))}) ${if (s("is_moving") == "true") "移动" else "静止"}" else "位置更新"
            }
            "android.bluetooth.scan" -> "附近 ${r.optInt("device_count", 0)} 个蓝牙"
            "android.device.battery" -> {
                val level = r.optDouble("level", 0.0)
                val pct = if (level > 1) level.toInt() else (level * 100).toInt()
                "$pct% ${if (s("charging") == "true") "充电" else "放电"}"
            }
            "android.device.dnd_changed" -> "勿扰: ${s("mode")}"
            "android.device.screen_on" -> "亮屏"
            "android.device.screen_off" -> "息屏"
            "android.device.unlock" -> "解锁"
            "android.device.boot" -> "开机"
            "android.network.wifi_connected" -> "WiFi: ${s("ssid")}"
            "android.network.wifi_disconnected" -> "WiFi 断开"
            "mobile.voice" -> s("transcript").take(80)
            "ai.parsed" -> {
                val d = r.optJSONObject("data")
                when (s("result_type")) {
                    "consumption" -> "${d?.optString("item", "") ?: ""} ¥${d?.optDouble("amount", 0.0)?.toInt() ?: 0}"
                    "todo" -> d?.optString("title", "") ?: ""
                    "note" -> (d?.optString("content", "") ?: "").take(60)
                    else -> "AI 解析"
                }
            }
            else -> et
        }
    }

    companion object {
        val ICONS = mapOf(
            "android.device.battery" to "🔋", "android.device.screen_on" to "📱", "android.device.screen_off" to "🌙",
            "android.device.unlock" to "🔓", "android.device.boot" to "⚡", "android.device.power_connected" to "🔌",
            "android.device.brightness" to "☀️", "android.device.dnd_changed" to "🔕", "android.network.wifi_connected" to "📶",
            "android.network.wifi_disconnected" to "📶", "android.sensor.steps" to "👟", "android.sensor.activity" to "🏃",
            "android.sensor.ambient" to "🌡️", "android.location.position" to "📍", "android.bluetooth.scan" to "📡",
            "android.usage.foreground" to "📲", "android.notification.posted" to "💬", "android.telephony.call" to "📞",
            "android.telephony.sms" to "💬", "android.media.playback" to "🎵", "android.media.screenshot" to "📸",
            "android.media.camera_photo" to "📷", "android.clipboard.copy" to "📋", "mobile.voice" to "🎤",
            "desktop.file.edit" to "📝", "desktop.app.foreground" to "💻", "desktop.git.commit" to "📌",
            "desktop.shell.command" to "▸", "desktop.clipboard.copy" to "📋", "desktop.system.lock" to "🔒",
            "desktop.system.unlock" to "🔓", "desktop.system.stats" to "📊", "desktop.browser.visit" to "🌐",
            "desktop.browser.idle" to "💤", "desktop.media.playback" to "🎵",
            "desktop.network.wifi_connected" to "📶", "desktop.network.wifi_disconnected" to "📶",
            "desktop.bluetooth.devices" to "🎧", "desktop.usb.devices" to "🔌",
            "ai.parsed" to "🧠", "ai.summary.daily" to "✨", "ai.summary.interval" to "✨",
        )
    }
}
