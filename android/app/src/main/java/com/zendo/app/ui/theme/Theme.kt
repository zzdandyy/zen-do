package com.zendo.app.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable

private val LightColors = lightColorScheme(
    primary = Amber,
    secondary = WarmBrown,
    tertiary = AiPurple,
    background = PageBg,
    surface = CardBg,
    surfaceVariant = Elevated,
    onPrimary = TextPrimary,
    onSecondary = TextPrimary,
    onTertiary = TextPrimary,
    onBackground = TextPrimary,
    onSurface = TextPrimary,
    onSurfaceVariant = TextSecondary,
    error = Red,
    outline = BorderSubtle,
)

private val DarkColors = darkColorScheme(
    primary = Amber,
    secondary = WarmBrown,
    tertiary = AiPurple,
    background = DarkBg,
    surface = DarkCard,
    surfaceVariant = DarkElevated,
    onPrimary = DarkTextPrimary,
    onSecondary = DarkTextPrimary,
    onTertiary = DarkTextPrimary,
    onBackground = DarkTextPrimary,
    onSurface = DarkTextPrimary,
    onSurfaceVariant = DarkTextSecondary,
    error = Red,
    outline = DarkBorder,
)

@Composable
fun ZendoTheme(
    darkTheme: Boolean = isSystemInDarkTheme(),
    content: @Composable () -> Unit,
) {
    MaterialTheme(
        colorScheme = if (darkTheme) DarkColors else LightColors,
        typography = ZendoTypography,
        content = content,
    )
}
