package com.zendo.app.collectors

import android.content.Context
import android.database.ContentObserver
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import com.zendo.app.data.Event
import org.json.JSONObject

class MediaStoreCollector(
    private val context: Context,
    private val pipeline: EventPipeline
) : EventCollector {
    override val name = "MediaStore"

    private var observer: ContentObserver? = null
    private var lastDateAdded: Long = 0

    override fun start() {
        lastDateAdded = System.currentTimeMillis() / 1000 - 10 // ignore images older than 10s before start
        observer = object : ContentObserver(Handler(Looper.getMainLooper())) {
            override fun onChange(selfChange: Boolean, uri: Uri?) {
                queryLatest()
            }
        }
        context.contentResolver.registerContentObserver(
            MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
            true,
            observer!!
        )
    }

    private fun queryLatest() {
        val projection = arrayOf(
            MediaStore.Images.Media.DISPLAY_NAME,
            MediaStore.Images.Media.RELATIVE_PATH,
            MediaStore.Images.Media.DATE_ADDED,
            MediaStore.Images.Media.WIDTH,
            MediaStore.Images.Media.HEIGHT,
            MediaStore.Images.Media.SIZE
        )
        val sortOrder = "${MediaStore.Images.Media.DATE_ADDED} DESC"
        val cursor = context.contentResolver.query(
            MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
            projection,
            "${MediaStore.Images.Media.DATE_ADDED} > ?",
            arrayOf(lastDateAdded.toString()),
            sortOrder
        ) ?: return

        cursor.use {
            if (it.moveToFirst()) {
                val dateAdded = it.getLong(2)
                lastDateAdded = dateAdded

                val displayName = it.getString(0) ?: ""
                val relativePath = it.getString(1) ?: ""
                val lower = (displayName + relativePath).lowercase()

                val isScreenshot = lower.contains("screenshot") ||
                    lower.contains("截屏") ||
                    lower.contains("截图")

                pipeline.offer(Event.create(
                    eventType = if (isScreenshot) "android.media.screenshot"
                                else "android.media.camera_photo",
                    rawData = JSONObject().apply {
                        put("file_name", displayName)
                        put("relative_path", relativePath)
                        put("date_added", dateAdded)
                        put("width", it.getInt(3))
                        put("height", it.getInt(4))
                        put("size_bytes", it.getLong(5))
                    }.toString()
                ))
            }
        }
    }

    override fun stop() {
        observer?.let { context.contentResolver.unregisterContentObserver(it) }
    }
}
