package com.zendo.app.ui.screens

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.zendo.app.ui.theme.*

@Composable
fun SummaryScreen(summaryMarkdown: String?, modifier: Modifier = Modifier) {
    if (summaryMarkdown == null) {
        Box(modifier = modifier.fillMaxSize().padding(32.dp), contentAlignment = androidx.compose.ui.Alignment.Center) {
            Text("No summary yet", style = MaterialTheme.typography.bodyLarge, color = TextMuted)
        }
        return
    }

    Column(
        modifier = modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
    ) {
        val sections = summaryMarkdown.split("\n## ")

        sections.forEachIndexed { i, section ->
            val lines = section.trim().split("\n")
            if (lines.isEmpty()) return@forEachIndexed

            val title = if (i == 0 && !section.startsWith("#")) "" else lines[0].trimStart('#', ' ')
            val content = if (title.isNotEmpty()) lines.drop(1).joinToString("\n") else lines.joinToString("\n")

            if (title.isNotEmpty()) {
                Text(
                    text = title,
                    style = MaterialTheme.typography.titleMedium,
                    color = AiPurple,
                    modifier = Modifier.padding(top = 20.dp, bottom = 8.dp),
                )
            } else if (i == 0 && content.isNotBlank()) {
                Text(
                    text = content.trim(),
                    style = MaterialTheme.typography.titleLarge,
                    color = TextPrimary,
                    modifier = Modifier.padding(bottom = 16.dp),
                )
                return@forEachIndexed
            }

            Text(
                text = content.trim(),
                style = MaterialTheme.typography.bodyMedium.copy(
                    lineHeight = 22.sp,
                    fontFamily = FontFamily.Default,
                ),
                color = TextSecondary,
            )
        }
    }
}
