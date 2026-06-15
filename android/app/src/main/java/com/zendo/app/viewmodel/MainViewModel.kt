package com.zendo.app.viewmodel

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.zendo.app.config.AppConfig
import com.zendo.app.data.Event
import com.zendo.app.data.EventRepository
import com.zendo.app.ui.screens.HomeStats
import com.zendo.app.ui.screens.Insight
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

                // Try to get AI daily summary from events
                val eventsJson = withContext(Dispatchers.IO) {
                    fetchJson("$baseUrl/events/default?limit=50")
                }
                if (eventsJson != null) {
                    val evts = eventsJson.optJSONArray("events")
                    if (evts != null) {
                        for (i in 0 until evts.length()) {
                            val e = evts.getJSONObject(i)
                            if (e.optString("event_type") == "ai.summary.daily") {
                                val rawStr = e.optString("raw_data", "{}")
                                try {
                                    val raw = JSONObject(rawStr)
                                    val summary = raw.optString("summary", "")
                                    if (summary.isNotBlank()) {
                                        _summaryMarkdown.value = summary
                                        val paras = summary.split("\n\n")
                                            .filter { it.isNotBlank() && !it.startsWith("#") }
                                        val excerpt = paras.take(2).joinToString("\n\n")
                                        _aiSummary.value = if (excerpt.length > 300) excerpt.take(300) + "..." else excerpt
                                    }
                                } catch (_: Exception) {}
                                break
                            }
                        }
                    }
                }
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
}
