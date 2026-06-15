package com.zendo.app.viewmodel

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.zendo.app.config.AppConfig
import com.zendo.app.data.Event
import com.zendo.app.data.EventRepository
import com.zendo.app.ui.screens.Insight
import com.zendo.app.ui.screens.OverviewCard
import com.zendo.app.ui.screens.RawEventItem
import com.zendo.app.ui.screens.TimelineBlock
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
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

    fun setVoiceActive(active: Boolean) { _voiceActive.value = active }
    fun setConnected(c: Boolean) { _connected.value = c }

    // ─── Home: AI Overview ──────────────────────

    private val _overviewText = MutableStateFlow<String?>(null)
    val overviewText: StateFlow<String?> = _overviewText

    private val _overviewCards = MutableStateFlow<List<OverviewCard>>(emptyList())
    val overviewCards: StateFlow<List<OverviewCard>> = _overviewCards

    private val _insights = MutableStateFlow<List<Insight>>(emptyList())
    val insights: StateFlow<List<Insight>> = _insights

    // ─── Activity: Timeline ─────────────────────

    private val _viewMode = MutableStateFlow(ViewMode.TIMELINE)
    val viewMode: StateFlow<ViewMode> = _viewMode

    fun toggleView() { _viewMode.value = if (_viewMode.value == ViewMode.TIMELINE) ViewMode.SUMMARY else ViewMode.TIMELINE }

    private val _activityBlocks = MutableStateFlow<List<TimelineBlock>>(emptyList())
    val activityBlocks: StateFlow<List<TimelineBlock>> = _activityBlocks

    private var _activityCursor: String? = null
    private var _activityHasMore = true
    private val _activityLoading = MutableStateFlow(false)
    val activityLoading: StateFlow<Boolean> = _activityLoading

    private val _snapshotOnly = MutableStateFlow(false)
    val snapshotOnly: StateFlow<Boolean> = _snapshotOnly

    private val _hourEvents = MutableStateFlow<Map<String, List<RawEventItem>>>(emptyMap())
    val hourEvents: StateFlow<Map<String, List<RawEventItem>>> = _hourEvents

    // ─── Summary ────────────────────────────────

    private val _summaryMarkdown = MutableStateFlow<String?>(null)
    val summaryMarkdown: StateFlow<String?> = _summaryMarkdown

    private val _summaryLoading = MutableStateFlow(false)
    val summaryLoading: StateFlow<Boolean> = _summaryLoading

    private val _summaryPeriod = MutableStateFlow("day")
    val summaryPeriod: StateFlow<String> = _summaryPeriod

    init {
        loadDay(LocalDate.now())
        loadHome()
    }

    // ─── Helpers ────────────────────────────────

    private fun restApiUrl(): String {
        val url = AppConfig.SERVER_URL
            .replace("ws://", "http://").replace("wss://", "https://")
        return if (url.contains("yuyuyu.uno")) "https://yuyuyu.uno/zen-do/api" else url
    }

    private fun fetchJson(urlStr: String): JSONObject? {
        try {
            val conn = URL(urlStr).openConnection() as HttpURLConnection
            conn.connectTimeout = 10000; conn.readTimeout = 10000
            conn.requestMethod = "GET"
            if (conn.responseCode != 200) return null
            val text = conn.inputStream.bufferedReader().use { it.readText() }
            return JSONObject(text)
        } catch (_: Exception) { return null }
    }

    private fun postJson(urlStr: String, body: String) {
        try {
            val conn = URL(urlStr).openConnection() as HttpURLConnection
            conn.connectTimeout = 10000; conn.readTimeout = 30000
            conn.requestMethod = "POST"; conn.doOutput = true
            conn.setRequestProperty("Content-Type", "application/json")
            conn.outputStream.use { it.write(body.toByteArray()) }
            conn.inputStream.use { it.readBytes() }
        } catch (_: Exception) {}
    }

    fun loadDay(date: LocalDate) {
        _currentDate.value = date
        viewModelScope.launch {
            repository.loadDay(date)
            _events.value = repository.events.value
        }
    }

    // ─── Home: Load overview + insights (parallel) ─

    fun loadHome() {
        viewModelScope.launch {
            try {
                val baseUrl = restApiUrl()
                val dateStr = _currentDate.value.toString()

                // Fetch overview + stats in parallel
                val ovDeferred = async(Dispatchers.IO) { fetchJson("$baseUrl/overview/default?date=$dateStr") }
                val statsDeferred = async(Dispatchers.IO) { fetchJson("$baseUrl/stats/default?period=today&with_insights=true&date=$dateStr") }

                val ovJson = ovDeferred.await()
                if (ovJson != null) {
                    _overviewText.value = ovJson.optString("text", null)
                    val cardsArr = ovJson.optJSONArray("cards")
                    if (cardsArr != null) {
                        val cards = mutableListOf<OverviewCard>()
                        for (i in 0 until cardsArr.length()) {
                            val c = cardsArr.getJSONObject(i)
                            cards.add(OverviewCard(
                                key = c.optString("key", ""), icon = c.optString("icon", ""),
                                label = c.optString("label", ""), value = c.opt("value")?.toString() ?: "—",
                                unit = c.optString("unit", ""), compare = c.optString("compare", null),
                                trend = c.optString("trend", null),
                            ))
                        }
                        _overviewCards.value = cards
                    }
                }

                val statsJson = statsDeferred.await()
                if (statsJson != null) {
                    val insArr = statsJson.optJSONArray("insights")
                    if (insArr != null) {
                        val list = mutableListOf<Insight>()
                        for (i in 0 until insArr.length()) {
                            val obj = insArr.getJSONObject(i)
                            list.add(Insight(
                                type = obj.optString("type", ""), level = obj.optString("level", ""),
                                title = obj.optString("title", ""), detail = obj.optString("detail", ""),
                                suggestion = obj.optString("suggestion", null),
                            ))
                        }
                        _insights.value = list
                    }
                }
            } catch (_: Exception) {}
        }
    }

    // ─── Activity: Snapshot timeline ─────────────

    fun loadActivity(reset: Boolean = false) {
        viewModelScope.launch {
            if (reset) _activityBlocks.value = emptyList()
            _activityLoading.value = true
            try {
                val baseUrl = restApiUrl()
                val dateStr = _currentDate.value.toString()
                // Only fetch interval summaries
                val json = withContext(Dispatchers.IO) {
                    fetchJson("$baseUrl/events/default?limit=50&type=ai.summary.interval")
                }
                if (json != null) {
                    _activityBlocks.value = buildTimeline(json, dateStr)
                }
            } catch (_: Exception) {}
            _activityLoading.value = false
        }
    }

    fun loadHourEvents(hour: String) {
        viewModelScope.launch {
            try {
                val baseUrl = restApiUrl()
                val dateStr = _currentDate.value.toString()
                val json = withContext(Dispatchers.IO) {
                    fetchJson("$baseUrl/events/default/hour?date=$dateStr&hour=$hour&limit=100")
                }
                if (json != null) {
                    val evts = json.optJSONArray("events") ?: return@launch
                    val items = mutableListOf<RawEventItem>()
                    for (i in 0 until evts.length()) {
                        items.add(formatRawEvent(evts.getJSONObject(i)))
                    }
                    _hourEvents.value = _hourEvents.value + (hour to items)
                }
            } catch (_: Exception) {}
        }
    }

    fun clearHourEvents() { _hourEvents.value = emptyMap() }

    // ─── Summary ────────────────────────────────

    fun setSummaryPeriod(period: String) {
        _summaryPeriod.value = period
    }

    fun generateSummary() {
        viewModelScope.launch {
            _summaryLoading.value = true
            try {
                val baseUrl = restApiUrl()
                withContext(Dispatchers.IO) {
                    postJson("$baseUrl/summary/default/${_currentDate.value}", "{}")
                }
                loadSummary()
            } catch (_: Exception) { _summaryLoading.value = false }
        }
    }

    fun loadSummary() {
        viewModelScope.launch {
            _summaryLoading.value = true
            try {
                val baseUrl = restApiUrl()
                val dateStr = _currentDate.value.toString()
                // Search events for ai.summary.daily (not GET on POST endpoint)
                val eventsJson = withContext(Dispatchers.IO) {
                    fetchJson("$baseUrl/events/default?limit=100&type=ai.summary.daily")
                }
                if (eventsJson != null) {
                    val evts = eventsJson.optJSONArray("events")
                    if (evts != null) {
                        for (i in 0 until evts.length()) {
                            val e = evts.getJSONObject(i)
                            val ts = e.optString("timestamp", "")
                            if (ts.startsWith(dateStr)) {
                                val raw = JSONObject(e.optString("raw_data", "{}"))
                                val s = raw.optString("summary", "")
                                if (s.isNotBlank()) { _summaryMarkdown.value = s; break }
                            }
                        }
                    }
                }
            } catch (_: Exception) {}
            _summaryLoading.value = false
        }
    }

    // ─── Timeline Builder (shared) ──────────────

    private fun buildTimeline(eventsJson: JSONObject?, dateStr: String): List<TimelineBlock> {
        val evts = eventsJson?.optJSONArray("events") ?: return emptyList()
        val intervals = mutableMapOf<String, String>()
        val regular = mutableListOf<JSONObject>()

        for (i in 0 until evts.length()) {
            val e = evts.getJSONObject(i)
            val ts = e.optString("timestamp", "")
            if (!ts.startsWith(dateStr)) continue

            val et = e.optString("event_type", "")
            val rawStr = e.optString("raw_data", "{}")

            if (et == "ai.summary.interval") {
                try {
                    val raw = JSONObject(rawStr)
                    val ws = raw.optString("window_start", "")
                    val sum = raw.optString("summary", "")
                    if (ws.isNotBlank() && sum.isNotBlank()) {
                        intervals[utcToBeijingHour(ws)] = sum
                    }
                } catch (_: Exception) {}
                continue
            }
            if (et.startsWith("ai.summary.")) continue
            regular.add(e)
        }

        val byHour = linkedMapOf<String, MutableList<JSONObject>>()
        for (e in regular) {
            val h = utcToBeijingHour(e.optString("timestamp", ""))
            byHour.getOrPut(h) { mutableListOf() }.add(e)
        }

        // Also create blocks for hours that have interval summaries but no regular events
        for (h in intervals.keys) {
            byHour.getOrPut(h) { mutableListOf() }
        }

        // Sort by hour
        val sortedHours = byHour.keys.sorted()
        return sortedHours.map { hour ->
            val hourEvents = byHour[hour] ?: mutableListOf()
            TimelineBlock(
                hour = hour,
                summary = intervals[hour],
                rawEvents = hourEvents.map { formatRawEvent(it) },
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
            "desktop.shell.command" -> "> ${s("cmd").take(80)}"
            "desktop.file.edit" -> "编辑了 ${r.optInt("count", r.optJSONArray("files")?.length() ?: 0)} 个文件"
            "desktop.app.foreground" -> "${s("app_name")}${if (s("window_title").isNotBlank()) " — ${s("window_title").take(40)}" else ""}"
            "desktop.browser.visit" -> s("title").take(60).ifBlank { s("url").take(60) }
            "desktop.system.stats" -> "CPU ${s("cpu_percent")}% 内存 ${s("memory_percent")}%"
            "desktop.network.wifi_connected" -> "WiFi: ${s("ssid")}"
            "desktop.network.wifi_disconnected" -> "WiFi 断开"
            "desktop.bluetooth.devices" -> "${r.optInt("device_count", 0)} 个蓝牙设备"
            "desktop.usb.devices" -> "${r.optInt("device_count", 0)} 个USB设备"
            "desktop.media.playback" -> "${s("source")}: ${s("title")} — ${s("artist")}"
            "desktop.system.lock" -> "锁屏"; "desktop.system.unlock" -> "解锁"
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
                listOfNotNull(if (lux.isNotBlank()) "${lux}lux" else null, if (p.isNotBlank()) "${p}hPa" else null)
                    .joinToString(", ").ifBlank { "环境" }
            }
            "android.location.position" -> {
                val lat = r.optDouble("lat", Double.NaN)
                if (!lat.isNaN()) "(${"%.2f".format(lat)}, ${"%.2f".format(r.optDouble("lng", 0.0))}) ${if (s("is_moving") == "true") "移动" else "静止"}"
                else "位置更新"
            }
            "android.bluetooth.scan" -> "附近 ${r.optInt("device_count", 0)} 个蓝牙"
            "android.device.battery" -> {
                val level = r.optDouble("level", 0.0)
                val pct = if (level > 1) level.toInt() else (level * 100).toInt()
                "$pct% ${if (s("charging") == "true") "充电" else "放电"}"
            }
            "android.device.dnd_changed" -> "勿扰: ${s("mode")}"
            "android.device.screen_on" -> "亮屏"; "android.device.screen_off" -> "息屏"
            "android.device.unlock" -> "解锁"; "android.device.boot" -> "开机"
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
        // Semantic icon IDs (matching Lucide naming for consistency with desktop)
        val ICONS = mapOf(
            "android.device.battery" to "battery_charging", "android.device.screen_on" to "sun",
            "android.device.screen_off" to "moon", "android.device.unlock" to "lock_open",
            "android.device.boot" to "power", "android.device.power_connected" to "plug",
            "android.device.brightness" to "sun_dim", "android.device.dnd_changed" to "bell_off",
            "android.network.wifi_connected" to "wifi", "android.network.wifi_disconnected" to "wifi_off",
            "android.network.bluetooth_connected" to "bluetooth",
            "android.sensor.steps" to "footprints", "android.sensor.activity" to "activity",
            "android.sensor.ambient" to "thermometer", "android.location.position" to "map_pin",
            "android.bluetooth.scan" to "radio", "android.usage.foreground" to "app_window",
            "android.notification.posted" to "message_circle", "android.telephony.call" to "phone",
            "android.telephony.sms" to "message_square", "android.media.playback" to "music",
            "android.media.screenshot" to "camera", "android.media.camera_photo" to "image",
            "android.clipboard.copy" to "clipboard", "mobile.voice" to "mic",
            "desktop.file.edit" to "file_edit", "desktop.app.foreground" to "monitor",
            "desktop.git.commit" to "git_commit", "desktop.shell.command" to "terminal",
            "desktop.clipboard.copy" to "clipboard", "desktop.system.lock" to "lock",
            "desktop.system.unlock" to "lock_open", "desktop.system.stats" to "cpu",
            "desktop.browser.visit" to "globe", "desktop.browser.idle" to "coffee",
            "desktop.media.playback" to "music", "desktop.network.wifi_connected" to "wifi",
            "desktop.network.wifi_disconnected" to "wifi_off", "desktop.bluetooth.devices" to "bluetooth",
            "desktop.usb.devices" to "usb", "ai.parsed" to "sparkles",
            "ai.summary.daily" to "sparkles", "ai.summary.interval" to "sparkles",
        )
    }
}
