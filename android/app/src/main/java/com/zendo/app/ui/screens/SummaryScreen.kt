package com.zendo.app.ui.screens

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AutoAwesome
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.zendo.app.ui.theme.*
import com.zendo.app.viewmodel.MainViewModel

@Composable
fun SummaryScreen(
    viewModel: MainViewModel,
    modifier: Modifier = Modifier,
) {
    val summary by viewModel.summaryMarkdown.collectAsState()
    val loading by viewModel.summaryLoading.collectAsState()
    val period by viewModel.summaryPeriod.collectAsState()

    val currentDate by viewModel.currentDate.collectAsState()
    LaunchedEffect(currentDate, period) {
        viewModel.loadSummary()
    }

    Column(
        modifier = modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
    ) {
        // Period toggle
        Row(
            modifier = Modifier.fillMaxWidth().padding(bottom = 16.dp),
            horizontalArrangement = Arrangement.Center,
        ) {
            listOf("day" to "日", "week" to "周", "month" to "月").forEach { (key, label) ->
                FilterChip(
                    selected = period == key,
                    onClick = { viewModel.setSummaryPeriod(key) },
                    label = { Text(label, style = MaterialTheme.typography.labelSmall) },
                    colors = FilterChipDefaults.filterChipColors(
                        selectedContainerColor = Elevated,
                        selectedLabelColor = Amber,
                    ),
                    modifier = Modifier.padding(horizontal = 4.dp),
                )
            }
        }

        // Header
        Row(
            modifier = Modifier.fillMaxWidth().padding(bottom = 16.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = when (period) {
                    "day" -> "✨ AI 每日总结"
                    "week" -> "📊 AI 周报"
                    "month" -> "📈 AI 月报"
                    else -> "AI 总结"
                },
                style = MaterialTheme.typography.headlineSmall,
                color = TextPrimary,
            )
            TextButton(onClick = { viewModel.generateSummary() }, enabled = !loading) {
                Text(if (loading) "生成中..." else "生成总结")
            }
        }

        if (loading) {
            Box(modifier = Modifier.fillMaxWidth().padding(32.dp), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(color = AiPurple)
            }
        } else if (summary.isNullOrBlank()) {
            Box(modifier = Modifier.fillMaxWidth().padding(32.dp), contentAlignment = Alignment.Center) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Icon(Icons.Default.AutoAwesome, null, tint = AiPurple, modifier = Modifier.size(48.dp))
                    Spacer(Modifier.height(12.dp))
                    Text("暂无总结", style = MaterialTheme.typography.titleMedium, color = TextPrimary)
                    Spacer(Modifier.height(4.dp))
                    Text("每日总结会在凌晨自动生成，或点击上方按钮立即生成", style = MaterialTheme.typography.bodySmall, color = TextMuted)
                }
            }
        } else {
            renderMarkdown(summary!!)
        }
    }
}

@Composable
private fun renderMarkdown(md: String) {
    val sections = md.split(Regex("(?=^## )", RegexOption.MULTILINE))
    sections.forEach { section ->
        val trimmed = section.trim()
        if (trimmed.isBlank()) return@forEach
        val lines = trimmed.lines()
        val headerLine = lines.first()
        val contentLines = lines.drop(1)

        if (headerLine.startsWith("## ")) {
            Text(
                text = headerLine.removePrefix("## ").trim(),
                style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold),
                color = AiPurple,
                modifier = Modifier.padding(top = 20.dp, bottom = 8.dp),
            )
        } else if (headerLine.startsWith("# ")) {
            Text(
                text = headerLine.removePrefix("# ").trim(),
                style = MaterialTheme.typography.headlineSmall,
                color = TextPrimary,
                modifier = Modifier.padding(bottom = 12.dp),
            )
        }

        val content = contentLines.joinToString("\n").trim()
        if (content.isNotBlank()) {
            val annotated = buildAnnotatedString {
                val boldPattern = Regex("\\*\\*(.+?)\\*\\*")
                var lastEnd = 0
                boldPattern.findAll(content).forEach { match ->
                    append(content.substring(lastEnd, match.range.first))
                    withStyle(SpanStyle(fontWeight = FontWeight.Bold, color = TextPrimary)) {
                        append(match.groupValues[1])
                    }
                    lastEnd = match.range.last + 1
                }
                if (lastEnd < content.length) append(content.substring(lastEnd))
            }

            Card(
                colors = CardDefaults.cardColors(containerColor = Elevated),
                shape = MaterialTheme.shapes.medium,
                modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
            ) {
                Text(
                    text = annotated,
                    style = MaterialTheme.typography.bodyMedium.copy(lineHeight = 22.sp),
                    color = TextSecondary,
                    modifier = Modifier.padding(12.dp),
                )
            }
        }
    }
}
