package com.zendo.app

import android.app.Application
import android.content.Intent
import com.zendo.app.service.ForegroundService

class ZendoApp : Application() {
    override fun onCreate() {
        super.onCreate()

        val intent = Intent(this, ForegroundService::class.java)
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.O) {
            startForegroundService(intent)
        } else {
            @Suppress("DEPRECATION")
            startService(intent)
        }
    }
}
