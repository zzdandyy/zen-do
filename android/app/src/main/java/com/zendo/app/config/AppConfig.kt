package com.zendo.app.config

/**
 * Single source of truth for server connection.
 *
 * Dev (emulator):  ws://10.0.2.2:8765
 * Dev (device):    ws://<lan-ip>:8765
 * Production:      wss://yuyuyu.uno
 */
object AppConfig {
    const val USER_ID = "default"
    const val SERVER_URL = "ws://10.0.2.2:8765"
}
