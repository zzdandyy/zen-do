package com.zendo.app.ui.components

import androidx.compose.foundation.layout.*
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
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

@Composable
fun EventCard(event: Event, modifier: Modifier = Modifier) {
    val dotColor = when (event.source) {
        "mobile" -> VoiceCyan
        "desktop" -> Accent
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
                    style = androidx.compose.material3.MaterialTheme.typography.bodyLarge,
                    color = TextPrimary,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
                Spacer(Modifier.height(2.dp))
                Text(
                    text = formatMeta(event),
                    style = androidx.compose.material3.MaterialTheme.typography.bodySmall,
                    color = TextMuted,
                )
            }
        }
    }
}

private val json = Json { ignoreUnknownKeys = true }

private fun formatTitle(event: Event): String {
    return when (event.eventType) {
        "mobile.voice" -> "🎙 Voice note"
        "ai.parsed" -> "AI parsed"
        "ai.summary" -> "Daily summary"
        "desktop.git.commit" -> {
            val msg = try {
                json.parseToJsonElement(event.rawData).jsonObject["raw"]?.jsonObject?.get("message")?.jsonPrimitive?.content ?: ""
            } catch (_: Exception) { "" }
            "📝 $msg"
        }
        "desktop.shell.command" -> {
            val cmd = try {
                json.parseToJsonElement(event.rawData).jsonObject["raw"]?.jsonObject?.get("command")?.jsonPrimitive?.content ?: ""
            } catch (_: Exception) { "" }
            "> $cmd"
        }
        "desktop.file.edit" -> {
            val files = try {
                json.parseToJsonElement(event.rawData).jsonObject["raw"]?.jsonObject?.get("files")?.jsonPrimitive?.content ?: ""
            } catch (_: Exception) { "" }
            "📄 $files"
        }
        "desktop.browser.visit" -> {
            val title = try {
                json.parseToJsonElement(event.rawData).jsonObject["raw"]?.jsonObject?.get("title")?.jsonPrimitive?.content ?: ""
            } catch (_: Exception) { "" }
            "🌐 $title"
        }
        "desktop.system.lock" -> "Screen locked"
        "desktop.system.unlock" -> "Screen unlocked"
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
