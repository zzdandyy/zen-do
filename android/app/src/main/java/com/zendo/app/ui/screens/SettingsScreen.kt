package com.zendo.app.ui.screens

import android.app.AppOpsManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Process
import android.provider.Settings
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import com.zendo.app.config.AppConfig
import com.zendo.app.ui.theme.*

@Composable
fun SettingsScreen(modifier: Modifier = Modifier, onBack: (() -> Unit)? = null) {
    val context = LocalContext.current

    Column(
        modifier = modifier.fillMaxSize().padding(16.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(bottom = 24.dp)) {
            if (onBack != null) {
                TextButton(onClick = onBack) {
                    Text("← 返回", color = Amber)
                }
                Spacer(Modifier.width(8.dp))
            }
            Text(
                text = "Settings",
                style = MaterialTheme.typography.headlineMedium,
                color = TextPrimary,
            )
        }

        // Permission status
        Card(
            colors = CardDefaults.cardColors(containerColor = Elevated),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(modifier = Modifier.padding(16.dp)) {
                Text("Permissions", style = MaterialTheme.typography.titleMedium, color = TextPrimary)
                Spacer(Modifier.height(8.dp))
                permissionItem(context, "Location", android.Manifest.permission.ACCESS_FINE_LOCATION)
                permissionItem(context, "Activity Recognition", if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) android.Manifest.permission.ACTIVITY_RECOGNITION else null)
                permissionItem(context, "Phone State", android.Manifest.permission.READ_PHONE_STATE)
                permissionItem(context, "SMS", android.Manifest.permission.READ_SMS)
                permissionItem(context, "Microphone", android.Manifest.permission.RECORD_AUDIO)
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    permissionItem(context, "Bluetooth Scan", android.Manifest.permission.BLUETOOTH_SCAN)
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    permissionItem(context, "Notifications", android.Manifest.permission.POST_NOTIFICATIONS)
                }

                Spacer(Modifier.height(8.dp))
                HorizontalDivider(color = Border, thickness = 0.5.dp)
                Spacer(Modifier.height(8.dp))

                specialPermissionItem(context, "Usage Access", Settings.ACTION_USAGE_ACCESS_SETTINGS)
                specialPermissionItem(context, "Notification Access", Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)
            }
        }

        Spacer(Modifier.height(12.dp))

        Card(
            colors = CardDefaults.cardColors(containerColor = Elevated),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(modifier = Modifier.padding(16.dp)) {
                Text("Device", style = MaterialTheme.typography.titleMedium, color = TextPrimary)
                Spacer(Modifier.height(8.dp))
                Text("User ID: ${AppConfig.USER_ID}", style = MaterialTheme.typography.bodyMedium, color = TextSecondary)
                Text("Server: ${AppConfig.SERVER_URL}", style = MaterialTheme.typography.bodyMedium, color = TextSecondary)
            }
        }

        Spacer(Modifier.height(12.dp))

        Card(
            colors = CardDefaults.cardColors(containerColor = Elevated),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(modifier = Modifier.padding(16.dp)) {
                Text("About", style = MaterialTheme.typography.titleMedium, color = TextPrimary)
                Spacer(Modifier.height(8.dp))
                Text("Zendo v0.1.0", style = MaterialTheme.typography.bodyMedium, color = TextSecondary)
                Text("Your passive personal data engine", style = MaterialTheme.typography.bodySmall, color = TextMuted)
            }
        }
    }
}

@Composable
private fun permissionItem(context: Context, label: String, permission: String?) {
    if (permission == null) return
    val granted = ContextCompat.checkSelfPermission(context, permission) == PackageManager.PERMISSION_GRANTED
    Text(
        text = "• $label: ${if (granted) "✓" else "✗"}",
        style = MaterialTheme.typography.bodyMedium,
        color = if (granted) Green else Red,
        modifier = Modifier.padding(vertical = 2.dp),
    )
}

@Composable
private fun specialPermissionItem(context: Context, label: String, action: String) {
    val isGranted = checkSpecialPermission(context, label)
    Text(
        text = "• $label: ${if (isGranted) "✓" else "✗"} (tap to open settings)",
        style = MaterialTheme.typography.bodyMedium,
        color = if (isGranted) Green else Red,
        modifier = Modifier
            .padding(vertical = 2.dp)
            .clickable {
                context.startActivity(Intent(action))
            },
    )
}

private fun checkSpecialPermission(context: Context, label: String): Boolean {
    return when (label) {
        "Usage Access" -> {
            try {
                val appOps = context.getSystemService(Context.APP_OPS_SERVICE) as AppOpsManager
                val mode = appOps.checkOpNoThrow(
                    AppOpsManager.OPSTR_GET_USAGE_STATS,
                    Process.myUid(),
                    context.packageName
                )
                mode == AppOpsManager.MODE_ALLOWED
            } catch (_: Exception) { false }
        }
        "Notification Access" -> {
            try {
                val listeners = Settings.Secure.getString(
                    context.contentResolver,
                    "enabled_notification_listeners"
                ) ?: ""
                listeners.contains(context.packageName)
            } catch (_: Exception) { false }
        }
        else -> false
    }
}
