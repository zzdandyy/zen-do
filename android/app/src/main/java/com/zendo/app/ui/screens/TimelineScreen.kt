package com.zendo.app.ui.screens

import androidx.compose.animation.animateContentSize
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.zendo.app.ui.theme.*
import com.zendo.app.viewmodel.MainViewModel

@Composable
fun TimelineScreen(viewModel: MainViewModel, modifier: Modifier = Modifier) {
    val blocks by viewModel.activityBlocks.collectAsState()
    val loading by viewModel.activityLoading.collectAsState()
    val hourEvents by viewModel.hourEvents.collectAsState()
    val currentDate by viewModel.currentDate.collectAsState()

    LaunchedEffect(currentDate) { viewModel.loadActivity(reset = true) }

    if (blocks.isEmpty() && !loading) {
        Box(modifier = modifier.fillMaxSize().padding(32.dp), contentAlignment = Alignment.Center) {
            Text("还没有记录", style = MaterialTheme.typography.bodyLarge, color = TextMuted)
        }
    } else {
        LazyColumn(
            modifier = modifier.fillMaxSize().padding(horizontal = 16.dp),
            contentPadding = PaddingValues(bottom = 80.dp),
        ) {
            items(blocks, key = { it.hour }) { block ->
                val expanded = hourEvents.containsKey(block.hour)
                val rawEvents = hourEvents[block.hour] ?: emptyList()

                Card(
                    shape = RoundedCornerShape(14.dp),
                    colors = CardDefaults.cardColors(containerColor = CardBg),
                    border = androidx.compose.foundation.BorderStroke(1.dp, BorderSubtle),
                    elevation = CardDefaults.cardElevation(defaultElevation = 1.dp),
                    modifier = Modifier.fillMaxWidth().padding(bottom = 6.dp),
                ) {
                    Column(
                        modifier = Modifier
                            .padding(14.dp)
                            .animateContentSize(tween(250, easing = FastOutSlowInEasing)),
                    ) {
                        Text(
                            "${block.hour}:00",
                            style = MaterialTheme.typography.labelSmall.copy(fontSize = 12.sp, fontWeight = FontWeight.SemiBold),
                            color = TextMuted,
                            modifier = Modifier.padding(bottom = 4.dp),
                        )

                        if (block.summary != null) {
                            Text(
                                block.summary,
                                style = MaterialTheme.typography.bodySmall.copy(fontSize = 14.sp),
                                color = TextSecondary,
                                lineHeight = 20.sp,
                            )
                            TextButton(
                                onClick = {
                                    if (expanded) viewModel.clearHourEvents()
                                    else viewModel.loadHourEvents(block.hour)
                                },
                                contentPadding = PaddingValues(top = 6.dp, bottom = 0.dp),
                            ) {
                                Text(
                                    if (expanded) "▾ 收起详情" else "▸ 查看详情",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = TextMuted,
                                )
                            }
                            if (expanded && rawEvents.isNotEmpty()) {
                                HorizontalDivider(color = BorderSubtle, modifier = Modifier.padding(vertical = 6.dp))
                                rawEvents.forEach { evt ->
                                    Row(
                                        modifier = Modifier.fillMaxWidth().padding(vertical = 3.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                    ) {
                                        Icon(getIconById(evt.icon), contentDescription = null, modifier = Modifier.size(14.dp), tint = TextMuted)
                                        Spacer(Modifier.width(8.dp))
                                        Text(evt.title, style = MaterialTheme.typography.bodySmall.copy(fontSize = 13.sp), color = TextSecondary,
                                            maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                                        Spacer(Modifier.width(8.dp))
                                        Text(evt.time, style = MaterialTheme.typography.labelSmall.copy(fontSize = 12.sp), color = TextMuted)
                                    }
                                }
                            } else if (expanded) {
                                Text("暂无事件", style = MaterialTheme.typography.labelSmall, color = TextMuted,
                                    modifier = Modifier.padding(top = 8.dp))
                            }
                        }
                    }
                }
            }
            if (loading) {
                item { Box(Modifier.fillMaxWidth().padding(16.dp), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(Modifier.size(20.dp), color = TextMuted, strokeWidth = 2.dp) }}
            }
        }
    }
}
