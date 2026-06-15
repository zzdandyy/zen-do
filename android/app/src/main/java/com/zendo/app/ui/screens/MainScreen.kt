package com.zendo.app.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.zendo.app.ui.theme.*
import com.zendo.app.viewmodel.MainViewModel
import java.time.LocalDate
import java.time.format.DateTimeFormatter

@Composable
fun MainScreen(viewModel: MainViewModel, onSettings: () -> Unit) {
    val currentDate by viewModel.currentDate.collectAsState()
    val viewMode by viewModel.viewMode.collectAsState()
    val summaryMarkdown by viewModel.summaryMarkdown.collectAsState()
    val connected by viewModel.connected.collectAsState()
    val voiceActive by viewModel.voiceActive.collectAsState()

    Box(modifier = Modifier.fillMaxSize().background(Deep)) {
        Column(modifier = Modifier.fillMaxSize()) {
            // Top bar
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 12.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "Zendo",
                    style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.Bold),
                    color = TextPrimary,
                )
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(
                        modifier = Modifier
                            .size(8.dp)
                            .background(
                                if (connected) SuccessGreen else TextMuted,
                                CircleShape,
                            ),
                    )
                    Spacer(Modifier.width(12.dp))
                    Icon(
                        imageVector = Icons.Default.Settings,
                        contentDescription = "Settings",
                        tint = TextSecondary,
                        modifier = Modifier.clickable { onSettings() },
                    )
                }
            }

            // Date bar
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 8.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "<",
                    style = MaterialTheme.typography.titleMedium,
                    color = Accent,
                    modifier = Modifier.clickable {
                        viewModel.loadDay(currentDate.minusDays(1))
                    },
                )
                Text(
                    text = formatDate(currentDate),
                    style = MaterialTheme.typography.titleMedium,
                    color = TextPrimary,
                    modifier = Modifier.clickable {
                        viewModel.loadDay(LocalDate.now())
                    },
                )
                Text(
                    text = ">",
                    style = MaterialTheme.typography.titleMedium,
                    color = Accent,
                    modifier = Modifier.clickable {
                        viewModel.loadDay(currentDate.plusDays(1))
                    },
                )
            }

            // View toggle
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 4.dp),
                horizontalArrangement = Arrangement.Center,
            ) {
                Text(
                    text = "Timeline",
                    style = MaterialTheme.typography.labelMedium,
                    color = if (viewMode == MainViewModel.ViewMode.TIMELINE) Accent else TextMuted,
                    modifier = Modifier.clickable { viewModel.toggleView() },
                )
                Text(
                    text = " / ",
                    style = MaterialTheme.typography.labelMedium,
                    color = TextMuted,
                )
                Text(
                    text = "Summary",
                    style = MaterialTheme.typography.labelMedium,
                    color = if (viewMode == MainViewModel.ViewMode.SUMMARY) Accent else TextMuted,
                    modifier = Modifier.clickable { viewModel.toggleView() },
                )
            }

            Spacer(Modifier.height(8.dp))
            HorizontalDivider(color = Border, thickness = 0.5.dp)

            // Content
            when (viewMode) {
                MainViewModel.ViewMode.TIMELINE -> TimelineScreen(viewModel)
                MainViewModel.ViewMode.SUMMARY -> SummaryScreen(viewModel = viewModel)
            }
        }

        // Voice overlay
        VoiceOverlay(
            isActive = voiceActive,
            onToggle = { viewModel.setVoiceActive(!voiceActive) },
        )
    }
}

private val dateFmt = DateTimeFormatter.ofPattern("EEEE, MMM d")

private fun formatDate(date: LocalDate): String {
    val today = LocalDate.now()
    return when {
        date == today -> "Today"
        date == today.minusDays(1) -> "Yesterday"
        else -> date.format(dateFmt)
    }
}

