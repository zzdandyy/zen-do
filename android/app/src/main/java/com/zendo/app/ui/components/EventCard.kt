package com.zendo.app.ui.components

import androidx.compose.foundation.layout.*
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.zendo.app.data.Event
import com.zendo.app.ui.theme.*
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlinx.serialization.json.*

@Composable
fun EventCard(event: Event, modifier: Modifier = Modifier) {
    val dotColor = when (event.source) {
        "mobile" -> Cyan
        "desktop" -> Amber
        "server" -> AiPurple
        else -> TextMuted
    }

    Column(
        modifier = modifier.padding(start = 16.dp, bottom = 12.dp),
    ) {
        Row {
            androidx.compose.foundation.Canvas(Modifier.size(10.dp).offset(y = 6.dp)) {
                drawCircle(color = dotColor)
            }
            Spacer(Modifier.width(12.dp))
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = formatTitle(event),
                    style = MaterialTheme.typography.bodyLarge,
                    color = TextPrimary,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
                Spacer(Modifier.height(2.dp))
                Text(
                    text = formatMeta(event),
                    style = MaterialTheme.typography.bodySmall,
                    color = TextMuted,
                )
            }
        }
    }
}

private val json = Json { ignoreUnknownKeys = true }

private fun rawField(event: Event, key: String): String {
    return try {
        val el = json.parseToJsonElement(event.rawData)
        val obj = el.jsonObject
        // rawData may be {raw:{...}} (server format) or flat {...} (local format)
        val inner = obj["raw"]?.jsonObject ?: obj
        inner[key]?.jsonPrimitive?.content ?: ""
    } catch (_: Exception) { "" }
}

private fun rawFieldOrDefault(event: Event, key: String, default: String): String {
    val v = rawField(event, key)
    return if (v.isBlank()) default else v
}

private fun formatTitle(event: Event): String {
    val raw = try {
        val el = json.parseToJsonElement(event.rawData)
        val obj = el.jsonObject
        // Normalize: local data is flat, server data is {raw:{...}}
        obj["raw"]?.jsonObject ?: obj
    } catch (_: Exception) { null }

    fun r(key: String): String = raw?.get(key)?.jsonPrimitive?.content ?: ""

    return when (event.eventType) {
        // ── Mobile ──
        "android.device.battery" -> {
            val level = r("level").toDoubleOrNull() ?: 0.0
            val pct = if (level > 1) level.toInt() else (level * 100).toInt()
            val charging = if (r("charging") == "true") "充电" else "放电"
            "电池 $pct% $charging"
        }
        "android.device.screen_on" -> "亮屏"
        "android.device.screen_off" -> "息屏"
        "android.device.unlock" -> "解锁"
        "android.device.boot" -> "开机"
        "android.device.power_connected" -> "接通电源"
        "android.device.power_disconnected" -> "断开电源"
        "android.device.brightness" -> "亮度 ${r("level")}"
        "android.device.dnd_changed" -> "勿扰模式: ${r("mode")}"
        "android.device.shutdown" -> "关机"
        "android.network.wifi_connected" -> "WiFi: ${r("ssid")}"
        "android.network.wifi_disconnected" -> "WiFi 断开"
        "android.network.bluetooth_connected" -> "蓝牙: ${r("device_name")}"
        "android.network.bluetooth_disconnected" -> "蓝牙断开: ${r("device_name")}"
        "android.network.headphone_plug" -> "耳机插入"
        "android.network.headphone_unplug" -> "耳机拔出"
        "android.bluetooth.scan" -> "附近 ${r("device_count")} 个蓝牙设备"
        "android.nfc.tag" -> "NFC: ${r("tag_id")}"
        "android.sensor.steps" -> "${r("cumulative_steps")} 步"
        "android.sensor.activity" -> "活动: ${r("type")}"
        "android.sensor.ambient" -> {
            val lux = r("light_lux")
            val pressure = r("pressure_hpa")
            listOfNotNull(
                if (lux.isNotBlank()) "${lux}lux" else null,
                if (pressure.isNotBlank()) "${pressure}hPa" else null,
            ).joinToString(", ").ifBlank { "环境" }
        }
        "android.location.position" -> {
            val lat = r("lat").toDoubleOrNull()
            val lng = r("lng").toDoubleOrNull()
            if (lat != null && lng != null) "(${lat.toInt()},${lng.toInt()}) ${if (r("is_moving") == "true") "移动" else "静止"}"
            else "位置更新"
        }
        "android.usage.foreground" -> r("app_name").ifBlank { r("package_name") }
        "android.notification.posted" -> {
            val app = r("app_name").ifBlank { r("package_name") }
            val title = (r("title") + r("text")).take(40)
            "$app: $title"
        }
        "android.notification.removed" -> "通知移除: ${r("package_name")}"
        "android.media.playback" -> "${r("title")} (${r("package_name")})"
        "android.media.screenshot" -> "截图 ${r("file_name")}"
        "android.media.camera_photo" -> "拍照 ${r("file_name")}"
        "android.clipboard.copy" -> "复制了 ${r("length")} 字"
        "android.telephony.call" -> {
            val type = r("type")
            val name = r("contact_name").ifBlank { r("number") }
            "$type $name"
        }
        "android.telephony.sms" -> {
            val addr = r("address").ifBlank { r("contact_name") }
            "短信 $addr: ${r("body").take(30)}"
        }
        "android.app.installed" -> "安装了 ${r("package_name")}"
        "android.app.removed" -> "卸载了 ${r("package_name")}"
        "android.app.updated" -> "更新了 ${r("package_name")}"
        "android.calendar.changed" -> "日历变更"
        "android.contacts.changed" -> "通讯录变更"

        // ── Desktop ──
        "desktop.file.edit" -> "编辑了 ${r("count").ifBlank { r("files")?.let { "文件" } ?: "文件" }}"
        "desktop.app.foreground" -> {
            val app = r("app_name")
            val title = r("window_title").take(40)
            if (title.isNotBlank()) "$app — $title" else app
        }
        "desktop.git.commit" -> r("message").take(80)
        "desktop.git.branch" -> "切换分支: ${r("from_branch")} → ${r("to_branch")}"
        "desktop.shell.command" -> "> ${r("cmd").take(80)}"
        "desktop.clipboard.copy" -> "复制了 ${r("length")} 字"
        "desktop.browser.visit" -> r("title").take(60).ifBlank { r("url").take(60) }
        "desktop.browser.idle" -> {
            val state = r("state")
            when (state) {
                "active" -> "浏览器活跃"
                "idle" -> "浏览器空闲"
                "locked" -> "浏览器锁屏"
                else -> "浏览器: $state"
            }
        }
        "desktop.system.lock" -> "锁屏"
        "desktop.system.unlock" -> "解锁"
        "desktop.system.stats" -> "CPU ${r("cpu_percent")}% 内存 ${r("memory_percent")}%"
        "desktop.network.wifi_connected" -> "WiFi: ${r("ssid")}"
        "desktop.network.wifi_disconnected" -> "WiFi 断开"
        "desktop.bluetooth.devices" -> "${r("device_count")} 个蓝牙设备"
        "desktop.usb.devices" -> "${r("device_count")} 个USB设备"
        "desktop.media.playback" -> "${r("title")} — ${r("artist")}"

        // ── AI ──
        "mobile.voice" -> r("transcript").take(80).ifBlank { "语音笔记" }
        "ai.parsed" -> {
            val resultType = r("result_type")
            val data = raw?.get("data")?.jsonObject
            fun d(key: String) = data?.get(key)?.jsonPrimitive?.content ?: ""
            when (resultType) {
                "consumption" -> "${d("item")} ¥${d("amount")}"
                "todo" -> d("title")
                "note" -> d("content").take(60)
                "command" -> "执行: ${d("command")}"
                else -> "AI 解析"
            }
        }
        "ai.summary.daily" -> "每日总结"
        "ai.summary.interval" -> "时段总结"
        "ai.summary.weekly" -> "周报"
        "ai.summary.monthly" -> "月报"
        "ai.insight" -> "洞察"

        else -> event.eventType
    }
}

private val timeFmt = DateTimeFormatter.ofPattern("HH:mm")
private fun formatMeta(event: Event): String {
    val time = Instant.ofEpochMilli(event.timestamp)
        .atZone(ZoneId.systemDefault())
        .format(timeFmt)
    return "$time · ${event.source}"
}
