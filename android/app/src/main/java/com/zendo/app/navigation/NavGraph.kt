package com.zendo.app.navigation

import androidx.compose.runtime.Composable
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import com.zendo.app.ui.screens.MainScreen
import com.zendo.app.ui.screens.SettingsScreen
import com.zendo.app.viewmodel.MainViewModel

@Composable
fun NavGraph(viewModel: MainViewModel) {
    val navController = rememberNavController()

    NavHost(navController = navController, startDestination = "main") {
        composable("main") {
            MainScreen(viewModel = viewModel, onSettings = {
                navController.navigate("settings")
            })
        }
        composable("settings") {
            SettingsScreen()
        }
    }
}
