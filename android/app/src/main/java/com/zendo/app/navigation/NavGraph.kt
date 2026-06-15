package com.zendo.app.navigation

import androidx.compose.animation.*
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.List
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Star
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.navigation.NavHostController
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument
import com.zendo.app.ui.screens.*
import com.zendo.app.ui.theme.*
import com.zendo.app.viewmodel.MainViewModel

data class BottomNavTab(val route: String, val label: String, val icon: ImageVector)

val tabs = listOf(
    BottomNavTab("home", "今日", Icons.Default.Home),
    BottomNavTab("timeline", "时间线", Icons.Default.List),
    BottomNavTab("summary", "总结", Icons.Default.Star),
    BottomNavTab("settings", "设置", Icons.Default.Settings),
)

@Composable
fun NavGraph(viewModel: MainViewModel) {
    val navController = rememberNavController()
    val backStackEntry by navController.currentBackStackEntryAsState()
    val currentRoute = backStackEntry?.destination?.route ?: "home"
    val showBottomBar = tabs.any { it.route == currentRoute }

    Scaffold(
        containerColor = PageBg,
        bottomBar = {
            if (showBottomBar) {
                NavigationBar(
                    containerColor = CardBg,
                    contentColor = TextPrimary,
                    tonalElevation = 0.dp,
                ) {
                    tabs.forEach { tab ->
                        val selected = currentRoute == tab.route
                        NavigationBarItem(
                            selected = selected,
                            onClick = {
                                if (currentRoute != tab.route) {
                                    navController.navigate(tab.route) {
                                        popUpTo("home") { saveState = true }
                                        launchSingleTop = true
                                        restoreState = true
                                    }
                                }
                            },
                            icon = { Icon(tab.icon, tab.label) },
                            label = { Text(tab.label, style = MaterialTheme.typography.labelSmall) },
                            colors = NavigationBarItemDefaults.colors(
                                selectedIconColor = Amber,
                                selectedTextColor = WarmBrown,
                                unselectedIconColor = TextMuted,
                                unselectedTextColor = TextMuted,
                                indicatorColor = Elevated,
                            ),
                        )
                    }
                }
            }
        }
    ) { padding ->
        NavHost(
            navController = navController,
            startDestination = "home",
            modifier = Modifier.padding(padding),
            enterTransition = { fadeIn(animationSpec = androidx.compose.animation.core.tween(200)) },
            exitTransition = { fadeOut(animationSpec = androidx.compose.animation.core.tween(150)) },
        ) {
            composable("home") {
                HomeScreen(
                    stats = viewModel.homeStats,
                    insights = viewModel.insights,
                    aiSummary = viewModel.aiSummary,
                    onRefresh = { viewModel.loadHome() },
                )
            }
            composable("timeline") {
                TimelineScreen(viewModel = viewModel)
            }
            composable("summary") {
                SummaryScreen(
                    summaryMarkdown = viewModel.summaryMarkdown.collectAsState().value,
                    loading = viewModel.summaryLoading.collectAsState().value,
                    onGenerate = { viewModel.generateSummary() },
                )
            }
            composable("settings") {
                SettingsScreen(onBack = { navController.popBackStack() })
            }
        }
    }
}
