package com.zendo.app.ui.screens

import androidx.compose.animation.*
import androidx.compose.animation.core.tween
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
import androidx.compose.material.icons.rounded.*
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
data class OverviewCard(
    val key: String,
    val icon: String,
    val label: String,
    val value: String,
    val unit: String,
    val compare: String? = null,
    val trend: String? = null,
)

fun getIconById(id: String): ImageVector = when (id) {
    "footprints" -> Icons.Rounded.DirectionsWalk; "activity" -> Icons.Rounded.DirectionsRun
    "code-2", "terminal" -> Icons.Rounded.Code; "shopping-cart" -> Icons.Rounded.ShoppingCart
    "smartphone" -> Icons.Rounded.PhoneAndroid; "bell" -> Icons.Rounded.Notifications
    "moon" -> Icons.Rounded.Bedtime; "sun" -> Icons.Rounded.WbSunny
    "battery_charging" -> Icons.Rounded.BatteryChargingFull; "power" -> Icons.Rounded.PowerSettingsNew
    "lock_open" -> Icons.Rounded.LockOpen; "lock" -> Icons.Rounded.Lock
    "wifi" -> Icons.Rounded.Wifi; "wifi_off" -> Icons.Rounded.WifiOff
    "bluetooth" -> Icons.Rounded.Bluetooth; "plug" -> Icons.Rounded.Power
    "map_pin" -> Icons.Rounded.LocationOn; "music" -> Icons.Rounded.MusicNote
    "phone" -> Icons.Rounded.Call; "camera" -> Icons.Rounded.CameraAlt
    "image" -> Icons.Rounded.Image; "clipboard" -> Icons.Rounded.ContentCopy
    "mic" -> Icons.Rounded.Mic; "file_edit" -> Icons.Rounded.Edit
    "monitor" -> Icons.Rounded.DesktopWindows; "git_commit" -> Icons.Rounded.Commit
    "cpu" -> Icons.Rounded.Memory; "globe" -> Icons.Rounded.Language
    "coffee" -> Icons.Rounded.Coffee; "message_circle" -> Icons.Rounded.Chat
    "message_square" -> Icons.Rounded.Message; "app_window" -> Icons.Rounded.OpenInBrowser
    "sparkles" -> Icons.Rounded.AutoAwesome; "lightbulb" -> Icons.Rounded.Lightbulb
    "radio" -> Icons.Rounded.BluetoothSearching; "thermometer" -> Icons.Rounded.DeviceThermostat
    "bell_off" -> Icons.Rounded.NotificationsOff; "sun_dim" -> Icons.Rounded.BrightnessMedium
    "usb" -> Icons.Rounded.Usb; "bar_chart_2" -> Icons.Rounded.BarChart
    "trending_up" -> Icons.Rounded.TrendingUp
    else -> Icons.Rounded.HelpOutline
}

data class Insight(
    val type: String = "",
    val level: String = "",
    val title: String = "",
    val detail: String = "",
    val suggestion: String? = null,
)

@Composable
fun HomeScreen(
    overviewText: StateFlow<String?>,
    overviewCards: StateFlow<List<OverviewCard>>,
    insights: StateFlow<List<Insight>>,
    onRefresh: () -> Unit,
) {
    val ovText by overviewText.collectAsState()
    val cards by overviewCards.collectAsState()
    val ins by insights.collectAsState()

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 16.dp)
    ) {
        Spacer(Modifier.height(8.dp))

        // AI Overview Text
        if (!ovText.isNullOrBlank()) {
            Card(
                shape = RoundedCornerShape(10.dp),
                colors = CardDefaults.cardColors(containerColor = CardBg),
                border = androidx.compose.foundation.BorderStroke(1.dp, BorderSubtle),
                elevation = CardDefaults.cardElevation(defaultElevation = 0.dp),
                modifier = Modifier
                    .fillMaxWidth()
                    .border(3.dp, AiPurple, RoundedCornerShape(topStart = 10.dp, bottomStart = 10.dp, topEnd = 0.dp, bottomEnd = 0.dp)),
            ) {
                Column(modifier = Modifier.padding(14.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text("✨", fontSize = 14.sp)
                        Spacer(Modifier.width(4.dp))
                        Text("今日概览", style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.SemiBold), color = AiPurple)
                    }
                    Spacer(Modifier.height(8.dp))
                    Text(ovText!!, style = MaterialTheme.typography.bodyMedium.copy(lineHeight = 22.sp), color = TextPrimary)
                }
            }
            Spacer(Modifier.height(16.dp))
        }

        // Clickable stat cards
        if (cards.isNotEmpty()) {
            var selectedCard by remember { mutableStateOf<String?>(null) }
            val selected = cards.find { it.key == selectedCard }

            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                cards.take(3).forEach { card ->
                    OverviewStatCard(card, selectedCard == card.key, Modifier.weight(1f)) {
                        selectedCard = if (selectedCard == card.key) null else card.key
                    }
                }
            }
            if (cards.size > 3) {
                Spacer(Modifier.height(8.dp))
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    cards.drop(3).forEach { card ->
                        OverviewStatCard(card, selectedCard == card.key, Modifier.weight(1f)) {
                            selectedCard = if (selectedCard == card.key) null else card.key
                        }
                    }
                }
            }

            // Expanded detail
            AnimatedVisibility(
                visible = selected != null,
                enter = fadeIn(tween(200)) + expandVertically(tween(200)),
                exit = fadeOut(tween(200)) + shrinkVertically(tween(200)),
            ) {
                if (selected != null) {
                    Spacer(Modifier.height(8.dp))
                    Card(shape = RoundedCornerShape(16.dp), colors = CardDefaults.cardColors(containerColor = Elevated)) {
                        Column(modifier = Modifier.padding(14.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Icon(getIconById(selected.icon), null, modifier = Modifier.size(16.dp), tint = TextSecondary)
                                Spacer(Modifier.width(6.dp))
                                Text("${selected.label} 详情", style = MaterialTheme.typography.labelMedium, color = TextSecondary)
                            }
                            Spacer(Modifier.height(6.dp))
                            Text("${selected.value}${selected.unit}", style = MaterialTheme.typography.headlineSmall.copy(fontWeight = FontWeight.Bold), color = TextPrimary)
                            if (selected.compare != null) {
                                val trendColor = if (selected.trend == "up") Green else if (selected.trend == "down") Orange else TextSecondary
                                Text("对比昨天：${selected.compare}", style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Medium), color = trendColor)
                            }
                        }
                    }
                }
            }

            Spacer(Modifier.height(16.dp))
        }

        // Insights
        if (ins.isNotEmpty()) {
            Text("洞察", style = MaterialTheme.typography.labelMedium, color = TextMuted, modifier = Modifier.padding(bottom = 8.dp))
            ins.forEach { insight -> InsightCard(insight); Spacer(Modifier.height(6.dp)) }
        }

        Spacer(Modifier.height(80.dp))
    }
}

@Composable
private fun OverviewStatCard(card: OverviewCard, selected: Boolean, modifier: Modifier, onClick: () -> Unit) {
    val icon = remember(card.icon) { getIconById(card.icon) }
    Card(
        modifier = modifier.clickable(onClick = onClick),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = if (selected) Elevated else CardBg),
        border = androidx.compose.foundation.BorderStroke(1.dp, if (selected) Amber else BorderSubtle),
        elevation = CardDefaults.cardElevation(defaultElevation = if (selected) 2.dp else 0.dp),
    ) {
        Column(modifier = Modifier.padding(14.dp)) {
            Icon(icon, null, modifier = Modifier.size(18.dp), tint = TextMuted)
            Spacer(Modifier.height(6.dp))
            Row(verticalAlignment = Alignment.Bottom) {
                Text(card.value, style = MaterialTheme.typography.headlineMedium.copy(fontWeight = FontWeight.Bold, fontSize = 22.sp), color = TextPrimary)
                if (card.unit.isNotBlank()) Text(card.unit, style = MaterialTheme.typography.bodySmall.copy(fontSize = 12.sp), color = TextMuted, modifier = Modifier.padding(start = 2.dp, bottom = 2.dp))
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(card.label, style = MaterialTheme.typography.bodySmall.copy(fontSize = 12.sp), color = TextMuted)
                if (card.compare != null) {
                    Spacer(Modifier.width(4.dp))
                    Text(card.compare, style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Bold, fontSize = 11.sp),
                        color = if (card.trend == "up") Green else if (card.trend == "down") Orange else TextMuted)
                }
            }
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
            Icon(levelIcon, contentDescription = null, tint = leftColor, modifier = Modifier.size(18.dp))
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
