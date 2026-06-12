package com.zendo.app.ui.screens

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.zendo.app.data.Event
import com.zendo.app.ui.components.EventCard
import com.zendo.app.ui.theme.*
import com.zendo.app.viewmodel.MainViewModel
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

@Composable
fun TimelineScreen(viewModel: MainViewModel, modifier: Modifier = Modifier) {
    val events by viewModel.repository.events.collectAsState()

    if (events.isEmpty()) {
        Box(modifier = modifier.fillMaxSize().padding(32.dp), contentAlignment = androidx.compose.ui.Alignment.Center) {
            Text("No events yet", style = MaterialTheme.typography.bodyLarge, color = TextMuted)
        }
        return
    }

    val grouped = events.groupBy { hourKey(it.timestamp) }

    LazyColumn(
        modifier = modifier.fillMaxSize().padding(horizontal = 16.dp),
        contentPadding = PaddingValues(vertical = 16.dp),
    ) {
        grouped.forEach { (hourLabel, hourEvents) ->
            item(key = hourLabel) {
                Text(
                    text = hourLabel,
                    style = MaterialTheme.typography.labelMedium,
                    color = TextSecondary,
                    modifier = Modifier.padding(bottom = 8.dp, top = if (grouped.keys.first() == hourLabel) 0.dp else 16.dp),
                )
            }
            items(hourEvents, key = { it.id }) { event ->
                EventCard(event = event)
            }
        }
    }
}

private val hourFmt = DateTimeFormatter.ofPattern("HH:00")

private fun hourKey(ts: Long): String {
    val instant = Instant.ofEpochMilli(ts).atZone(ZoneId.systemDefault())
    return instant.format(hourFmt)
}
