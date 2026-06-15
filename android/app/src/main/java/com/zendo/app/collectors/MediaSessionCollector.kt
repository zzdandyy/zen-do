package com.zendo.app.collectors

import android.content.Context
import android.media.session.MediaController
import android.media.session.MediaSessionManager
import android.media.session.PlaybackState
import com.zendo.app.data.Event
import org.json.JSONObject

class MediaSessionCollector(
    private val context: Context,
    private val pipeline: EventPipeline
) : EventCollector {
    override val name = "MediaSession"

    private val sessionManager = context.getSystemService(Context.MEDIA_SESSION_SERVICE) as MediaSessionManager
    private var lastPackage: String? = null
    private var lastTitle: String? = null
    private var lastState: Int = PlaybackState.STATE_NONE

    private val sessionsListener = MediaSessionManager.OnActiveSessionsChangedListener { controllers ->
        lastPackage = null
        lastTitle = null
        lastState = PlaybackState.STATE_NONE
        controllers?.forEach { it.registerCallback(playbackCallback) }
    }

    private val playbackCallback = object : MediaController.Callback() {
        override fun onPlaybackStateChanged(state: PlaybackState?) {
            if (state == null) return
            if (state.state == lastState) return
            lastState = state.state

            val type = playbackStateName(state.state)
            val meta = currentMetadata() ?: return
            if (meta.first == lastPackage && meta.second == lastTitle && type == "playing") return
            lastPackage = meta.first
            lastTitle = meta.second

            pipeline.offer(Event.create(
                eventType = "android.media.playback",
                rawData = JSONObject().apply {
                    put("package_name", meta.first)
                    put("title", meta.second)
                    put("state", type)
                    put("position_ms", state.position)
                }.toString()
            ))
        }
    }

    private fun currentMetadata(): Pair<String?, String?>? {
        for (ctrl in (sessionManager.getActiveSessions(null) ?: emptyList())) {
            val meta = ctrl.metadata ?: continue
            val title = meta.getString(android.media.MediaMetadata.METADATA_KEY_TITLE)
                ?: meta.getString(android.media.MediaMetadata.METADATA_KEY_DISPLAY_TITLE)
            if (!title.isNullOrBlank()) return Pair(ctrl.packageName, title)
            ctrl.unregisterCallback(playbackCallback)
        }
        return null
    }

    override fun start() {
        sessionManager.addOnActiveSessionsChangedListener(sessionsListener, null)
        for (ctrl in (sessionManager.getActiveSessions(null) ?: emptyList())) {
            ctrl.registerCallback(playbackCallback)
        }
    }

    override fun stop() {
        sessionManager.removeOnActiveSessionsChangedListener(sessionsListener)
    }

    companion object {
        fun playbackStateName(state: Int): String = when (state) {
            PlaybackState.STATE_PLAYING -> "playing"
            PlaybackState.STATE_PAUSED -> "paused"
            PlaybackState.STATE_STOPPED -> "stopped"
            PlaybackState.STATE_BUFFERING -> "buffering"
            PlaybackState.STATE_FAST_FORWARDING -> "seeking"
            PlaybackState.STATE_REWINDING -> "seeking"
            else -> "unknown"
        }
    }
}
