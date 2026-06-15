package com.zendo.app.ui.screens

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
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
    val snapshotOnly by viewModel.snapshotOnly.collectAsState()
    val loading by viewModel.activityLoading.collectAsState()

    val listState = rememberLazyListState()

    // Load on first composition
    LaunchedEffect(Unit) {
        viewModel.loadActivity(reset = true)
    }

    // Pagination: load more when nearing the end
    val shouldLoadMore = remember {
        derivedStateOf {
            val lastVisible = listState.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0
            val total = listState.layoutInfo.totalItemsCount
            lastVisible >= total - 3 && total > 0
        }
    }
    LaunchedEffect(shouldLoadMore.value) {
        if (shouldLoadMore.value && !loading) {
            viewModel.loadActivity(reset = false)
        }
    }

    Column(modifier = modifier.fillMaxSize().padding(horizontal = 16.dp)) {
        // Snapshot / All toggle
        Row(
            modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp),
            horizontalArrangement = Arrangement.Center,
        ) {
            FilterChip(
                selected = snapshotOnly,
                onClick = { viewModel.toggleSnapshot() },
                label = { Text("快照", style = MaterialTheme.typography.labelSmall) },
                colors = FilterChipDefaults.filterChipColors(
                    selectedContainerColor = Elevated,
                    selectedLabelColor = Amber,
                ),
                modifier = Modifier.padding(end = 8.dp),
            )
            FilterChip(
                selected = !snapshotOnly,
                onClick = { viewModel.toggleSnapshot() },
                label = { Text("全部", style = MaterialTheme.typography.labelSmall) },
                colors = FilterChipDefaults.filterChipColors(
                    selectedContainerColor = Elevated,
                    selectedLabelColor = Amber,
                ),
            )
        }

        // Activity blocks
        val displayBlocks = if (snapshotOnly) blocks.filter { it.summary != null } else blocks

        if (displayBlocks.isEmpty() && !loading) {
            Box(modifier = Modifier.fillMaxSize().padding(32.dp), contentAlignment = Alignment.Center) {
                Text(if (snapshotOnly) "暂无快照" else "还没有记录", style = MaterialTheme.typography.bodyLarge, color = TextMuted)
            }
        } else {
            LazyColumn(state = listState, contentPadding = PaddingValues(bottom = 80.dp)) {
                items(displayBlocks, key = { it.hour }) { block ->
                    ActivityBlockCard(block)
                    Spacer(Modifier.height(6.dp))
                }
                if (loading) {
                    item {
                        Box(modifier = Modifier.fillMaxWidth().padding(16.dp), contentAlignment = Alignment.Center) {
                            CircularProgressIndicator(modifier = Modifier.size(20.dp), color = TextMuted, strokeWidth = 2.dp)
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun ActivityBlockCard(block: TimelineBlock) {
    var expanded by remember { mutableStateOf(false) }

    Card(
        shape = RoundedCornerShape(10.dp),
        colors = CardDefaults.cardColors(containerColor = CardBg),
        border = androidx.compose.foundation.BorderStroke(1.dp, BorderSubtle),
        elevation = CardDefaults.cardElevation(defaultElevation = 0.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(modifier = Modifier.padding(12.dp)) {
            Text(
                text = "${block.hour}:00",
                style = MaterialTheme.typography.labelSmall,
                color = TextMuted,
                modifier = Modifier.padding(bottom = 4.dp),
            )

            if (block.summary != null) {
                Text(
                    text = block.summary,
                    style = MaterialTheme.typography.bodySmall,
                    color = TextSecondary,
                    lineHeight = 20.sp,
                )
                if (block.rawEvents.isNotEmpty()) {
                    Spacer(Modifier.height(6.dp))
                    TextButton(onClick = { expanded = !expanded }, contentPadding = PaddingValues(0.dp)) {
                        Text(
                            text = if (expanded) "▾ 收起 ${block.rawEvents.size} 条事件" else "▸ 查看 ${block.rawEvents.size} 条事件",
                            style = MaterialTheme.typography.labelSmall,
                            color = TextMuted,
                        )
                    }
                    if (expanded) {
                        HorizontalDivider(color = BorderSubtle, modifier = Modifier.padding(vertical = 4.dp))
                        block.rawEvents.forEach { evt ->
                            Row(
                                modifier = Modifier.fillMaxWidth().padding(vertical = 3.dp),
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
                                Text(evt.time, style = MaterialTheme.typography.labelSmall, color = TextMuted)
                            }
                        }
                    }
                }
            } else {
                // No summary — raw events directly
                block.rawEvents.forEach { evt ->
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(vertical = 3.dp),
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
                        Text(evt.time, style = MaterialTheme.typography.labelSmall, color = TextMuted)
                    }
                }
            }
        }
    }
}
