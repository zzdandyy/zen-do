package com.zendo.app.ui.screens

import androidx.compose.animation.*
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.zendo.app.ui.theme.*
import kotlinx.coroutines.flow.StateFlow

data class TimelineBlock(
    val hour: String,
    val summary: String?,
    val rawEvents: List<RawEventItem>,
)
data class RawEventItem(
    val icon: String,
    val title: String,
    val time: String,
)
data class HomeStats(
    val steps: Int = 0,
    val codingMinutes: Double = 0.0,
    val totalSpent: Double = 0.0,
    val screenMinutes: Double = 0.0,
    val notificationCount: Int = 0,
    val sleepHours: Double = 0.0,
    val gitCommits: Int = 0,
    val avgBatteryTemp: Double? = null,
    val date: String = "",
)

data class Insight(
    val type: String = "",
    val level: String = "",
    val title: String = "",
    val detail: String = "",
    val suggestion: String? = null,
)

data class HomeState(
    val stats: HomeStats = HomeStats(),
    val insights: List<Insight> = emptyList(),
    val aiSummary: String = "",
    val loading: Boolean = false,
)

@Composable
fun HomeScreen(
    stats: StateFlow<HomeStats?>,
    insights: StateFlow<List<Insight>>,
    aiSummary: StateFlow<String>,
    events: StateFlow<List<TimelineBlock>>,
    onRefresh: () -> Unit,
) {
    val s by stats.collectAsState()
    val ins by insights.collectAsState()
    val ai by aiSummary.collectAsState()
    val blocks by events.collectAsState()

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 16.dp)
    ) {
        Spacer(Modifier.height(8.dp))

        // Stats Grid
        if (s != null) {
            StatsGrid(s!!)
        }

        Spacer(Modifier.height(16.dp))

        // AI Summary Card
        if (ai.isNotBlank()) {
            AiNarrativeCard(ai)
            Spacer(Modifier.height(16.dp))
        }

        // Activity Timeline
        if (blocks.isNotEmpty()) {
            Text(
                "活动",
                style = MaterialTheme.typography.labelMedium,
                color = TextMuted,
                modifier = Modifier.padding(bottom = 8.dp),
            )
            blocks.forEach { block ->
                TimelineBlockCard(block)
                Spacer(Modifier.height(6.dp))
            }
            Spacer(Modifier.height(16.dp))
        }

        // Insights
        if (ins.isNotEmpty()) {
            Text(
                "洞察",
                style = MaterialTheme.typography.labelMedium,
                color = TextMuted,
                modifier = Modifier.padding(bottom = 8.dp),
            )
            ins.forEach { insight ->
                InsightCard(insight)
                Spacer(Modifier.height(6.dp))
            }
        }
        Spacer(Modifier.height(80.dp)) // bottom nav space
    }
}

@Composable
private fun StatsGrid(stats: HomeStats) {
    Column {
        Text(
            "今日概览",
            style = MaterialTheme.typography.labelMedium,
            color = TextMuted,
            modifier = Modifier.padding(bottom = 8.dp),
        )
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            StatCard(icon = Icons.Default.DirectionsWalk, value = fmtNum(stats.steps), unit = "步", label = "步数", modifier = Modifier.weight(1f))
            StatCard(icon = Icons.Default.Code, value = fmtMin(stats.codingMinutes), unit = "", label = "编码", modifier = Modifier.weight(1f))
            StatCard(icon = Icons.Default.ShoppingCart, value = "¥${stats.totalSpent.toInt()}", unit = "", label = "消费", modifier = Modifier.weight(1f))
        }
        Spacer(Modifier.height(8.dp))
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            StatCard(icon = Icons.Default.PhoneAndroid, value = fmtMin(stats.screenMinutes), unit = "", label = "屏幕", modifier = Modifier.weight(1f))
            StatCard(icon = Icons.Default.Notifications, value = "${stats.notificationCount}", unit = "条", label = "通知", modifier = Modifier.weight(1f))
            StatCard(icon = Icons.Default.Bedtime, value = if (stats.sleepHours > 0) "${stats.sleepHours}h" else "—", unit = "", label = "睡眠", modifier = Modifier.weight(1f))
        }
    }
}

@Composable
private fun StatCard(icon: ImageVector, value: String, unit: String, label: String, modifier: Modifier) {
    Card(
        modifier = modifier,
        shape = RoundedCornerShape(10.dp),
        colors = CardDefaults.cardColors(containerColor = CardBg),
        border = androidx.compose.foundation.BorderStroke(1.dp, BorderSubtle),
        elevation = CardDefaults.cardElevation(defaultElevation = 0.dp),
    ) {
        Column(modifier = Modifier.padding(12.dp)) {
            Icon(icon, null, modifier = Modifier.size(16.dp), tint = TextMuted)
            Spacer(Modifier.height(4.dp))
            Row(verticalAlignment = Alignment.Bottom) {
                Text(value, style = MaterialTheme.typography.headlineMedium.copy(fontWeight = FontWeight.Bold, fontSize = 22.sp), color = TextPrimary)
                if (unit.isNotBlank()) {
                    Text(unit, style = MaterialTheme.typography.bodySmall.copy(fontSize = 13.sp), color = TextMuted, modifier = Modifier.padding(start = 2.dp, bottom = 2.dp))
                }
            }
            Text(label, style = MaterialTheme.typography.bodySmall, color = TextMuted)
        }
    }
}

@Composable
private fun AiNarrativeCard(text: String) {
    Card(
        shape = RoundedCornerShape(10.dp),
        colors = CardDefaults.cardColors(containerColor = CardBg),
        border = androidx.compose.foundation.BorderStroke(1.dp, BorderSubtle),
        elevation = CardDefaults.cardElevation(defaultElevation = 0.dp),
        modifier = Modifier
            .fillMaxWidth()
            .border(3.dp, AiPurple, RoundedCornerShape(topStart = 10.dp, bottomStart = 10.dp, topEnd = 0.dp, bottomEnd = 0.dp)),
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("✨", fontSize = 14.sp)
                Spacer(Modifier.width(4.dp))
                Text("AI 总结", style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.SemiBold), color = AiPurple)
            }
            Spacer(Modifier.height(8.dp))
            Text(text, style = MaterialTheme.typography.bodyMedium.copy(lineHeight = 22.sp), color = TextPrimary)
        }
    }
}

@Composable
private fun InsightCard(insight: Insight) {
    val levelIcon = when (insight.level) {
        "warning" -> Icons.Default.Warning
        "praise" -> Icons.Default.EmojiEvents
        "anomaly" -> Icons.Default.Error
        else -> Icons.Default.Lightbulb
    }
    val leftColor = when (insight.level) {
        "warning" -> Orange
        "praise" -> Green
        "anomaly" -> Red
        else -> Blue
    }

    Card(
        shape = RoundedCornerShape(10.dp),
        colors = CardDefaults.cardColors(containerColor = CardBg),
        border = androidx.compose.foundation.BorderStroke(1.dp, BorderSubtle),
        elevation = CardDefaults.cardElevation(defaultElevation = 0.dp),
        modifier = Modifier
            .fillMaxWidth()
            .border(3.dp, leftColor, RoundedCornerShape(topStart = 10.dp, bottomStart = 10.dp, topEnd = 0.dp, bottomEnd = 0.dp)),
    ) {
        Row(modifier = Modifier.padding(12.dp), verticalAlignment = Alignment.Top) {
            Icon(levelIcon, null, tint = leftColor, modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(8.dp))
            Column {
                Text(insight.title, style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.SemiBold), color = TextPrimary)
                Text(insight.detail, style = MaterialTheme.typography.bodySmall, color = TextSecondary, modifier = Modifier.padding(top = 2.dp))
                if (insight.suggestion != null) {
                    Text(insight.suggestion, style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.SemiBold), color = Amber, modifier = Modifier.padding(top = 4.dp))
                }
            }
        }
    }
}

@Composable
private fun TimelineBlockCard(block: TimelineBlock) {
    var expanded by remember { mutableStateOf(false) }

    Card(
        shape = RoundedCornerShape(10.dp),
        colors = CardDefaults.cardColors(containerColor = CardBg),
        border = androidx.compose.foundation.BorderStroke(1.dp, BorderSubtle),
        elevation = CardDefaults.cardElevation(defaultElevation = 0.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(modifier = Modifier.padding(12.dp)) {
            // Hour header
            Text(
                text = "${block.hour}:00",
                style = MaterialTheme.typography.labelSmall,
                color = TextMuted,
                modifier = Modifier.padding(bottom = 4.dp),
            )

            if (block.summary != null) {
                // Interval summary + expandable raw events
                Text(
                    text = block.summary,
                    style = MaterialTheme.typography.bodySmall,
                    color = TextSecondary,
                    lineHeight = 20.sp,
                )
                Spacer(Modifier.height(6.dp))
                TextButton(
                    onClick = { expanded = !expanded },
                    contentPadding = PaddingValues(0.dp),
                ) {
                    Text(
                        text = if (expanded) "▾ 收起 ${block.rawEvents.size} 条事件" else "▸ 查看 ${block.rawEvents.size} 条事件",
                        style = MaterialTheme.typography.labelSmall,
                        color = TextMuted,
                    )
                }
                if (expanded) {
                    Divider(color = BorderSubtle, modifier = Modifier.padding(vertical = 4.dp))
                    block.rawEvents.forEach { evt ->
                        RawEventRow(evt)
                    }
                }
            } else {
                // No summary — show raw events directly
                block.rawEvents.forEach { evt ->
                    RawEventRow(evt)
                }
            }
        }
    }
}

@Composable
private fun RawEventRow(evt: RawEventItem) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 3.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(evt.icon, fontSize = 12.sp)
        Spacer(Modifier.width(8.dp))
        Text(
            text = evt.title,
            style = MaterialTheme.typography.bodySmall,
            color = TextSecondary,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f),
        )
        Spacer(Modifier.width(8.dp))
        Text(
            text = evt.time,
            style = MaterialTheme.typography.labelSmall,
            color = TextMuted,
        )
    }
}

private fun fmtNum(n: Int): String = if (n >= 1000) "${(n / 1000.0).toInt()}k" else n.toString()
private fun fmtMin(m: Double): String = when {
    m <= 0 -> "—"
    m >= 60 -> "${(m / 60).toInt()}h"
    else -> "${m.toInt()}m"
}
