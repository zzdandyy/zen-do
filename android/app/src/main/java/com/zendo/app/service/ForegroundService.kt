package com.zendo.app.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.util.Log
import com.zendo.app.MainActivity
import com.zendo.app.collectors.*
import com.zendo.app.config.AppConfig
import com.zendo.app.data.EventDao
import com.zendo.app.data.AppDatabase
import com.zendo.app.data.WsClient

class ForegroundService : Service() {
    private lateinit var dao: EventDao
    private lateinit var pipeline: EventPipeline
    private lateinit var wsClient: WsClient
    private var wakeLock: PowerManager.WakeLock? = null
    private val collectors = mutableListOf<EventCollector>()

    override fun onCreate() {
        super.onCreate()
        Log.i(TAG, "onCreate")

        // Room
        val db = AppDatabase.get(this)
        dao = db.eventDao()

        // WebSocket
        wsClient = WsClient(AppConfig.SERVER_URL, AppConfig.USER_ID)
        wsClient.connect()

        // Pipeline
        pipeline = EventPipeline(dao, wsClient)
        pipeline.start()

        // Collectors — register in priority order
        registerCollector(DeviceStateCollector(this, pipeline))
        registerCollector(NetworkCollector(this, pipeline))
        registerCollector(StepCollector(this, pipeline))
        registerCollector(LocationCollector(this, pipeline))
        registerCollector(ActivityCollector(this, pipeline))
        registerCollector(UsageStatsCollector(this, pipeline))
        registerCollector(MediaSessionCollector(this, pipeline))
        registerCollector(AppInstallCollector(this, pipeline))
        registerCollector(ClipboardCollector(this, pipeline))
        registerCollector(TelephonyCollector(this, pipeline))
        registerCollector(SmsCollector(this, pipeline))
        registerCollector(ContactsCollector(this, pipeline))
        registerCollector(CalendarCollector(this, pipeline))
        registerCollector(BluetoothCollector(this, pipeline))
        registerCollector(AmbientSensorCollector(this, pipeline))
        registerCollector(MediaStoreCollector(this, pipeline))
        registerCollector(SystemSettingsCollector(this, pipeline))
        registerCollector(VoiceCollector(this, pipeline))

        // Wire static pipelines
        NotificationListener.pipeline = pipeline
        NfcCollector.pipeline = pipeline

        // WakeLock
        val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
        wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "zendo:foreground").apply {
            acquire()
        }

        // Notification
        startForeground(NOTIFICATION_ID, buildNotification())
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        Log.i(TAG, "onStartCommand")
        return START_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        Log.i(TAG, "onDestroy")
        collectors.forEach { it.stop() }
        pipeline.stop()
        wsClient.disconnect()
        wakeLock?.release()
        super.onDestroy()
    }

    fun registerCollector(collector: EventCollector) {
        collectors.add(collector)
        try {
            collector.start()
        } catch (e: Exception) {
            Log.w(TAG, "${collector.name} collector failed to start: ${e.message}")
        }
    }

    private fun buildNotification(): Notification {
        val channelId = "zendo_foreground"
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(
                channelId,
                "Zendo 监测",
                NotificationManager.IMPORTANCE_LOW
            ).apply {
                description = "Zendo 数据采集服务状态"
            }
            val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            nm.createNotificationChannel(channel)
        }

        val pendingIntent = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )

        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, channelId)
                .setContentTitle("Zendo 正在监测")
                .setContentText("正在采集数据")
                .setSmallIcon(android.R.drawable.ic_menu_info_details)
                .setContentIntent(pendingIntent)
                .setOngoing(true)
                .build()
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
                .setContentTitle("Zendo 正在监测")
                .setContentText("正在采集数据")
                .setSmallIcon(android.R.drawable.ic_menu_info_details)
                .setContentIntent(pendingIntent)
                .setOngoing(true)
                .setPriority(Notification.PRIORITY_LOW)
                .build()
        }
    }

    companion object {
        const val TAG = "ForegroundService"
        const val NOTIFICATION_ID = 1001
    }
}
