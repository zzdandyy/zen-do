package com.zendo.app.collectors

import android.content.Context
import android.media.MediaRecorder
import com.zendo.app.data.Event
import kotlinx.coroutines.*
import org.json.JSONObject
import java.io.File
import java.time.Instant

class VoiceCollector(
    private val context: Context,
    private val pipeline: EventPipeline
) : EventCollector {
    override val name = "Voice"

    private var recorder: MediaRecorder? = null
    private var outputFile: File? = null
    private var startTime = 0L

    val isRecording: Boolean get() = recorder != null

    /**
     * Start recording. Called from UI (VoiceOverlay).
     */
    fun startRecording(): Boolean {
        return try {
            val dir = context.cacheDir
            outputFile = File(dir, "voice_${System.currentTimeMillis()}.aac")

            recorder = MediaRecorder().apply {
                setAudioSource(MediaRecorder.AudioSource.MIC)
                setOutputFormat(MediaRecorder.OutputFormat.AAC_ADTS)
                setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
                setAudioSamplingRate(16000)
                setAudioChannels(1)
                setAudioEncodingBitRate(64000)
                setOutputFile(outputFile!!.absolutePath)
                prepare()
                start()
            }
            startTime = System.currentTimeMillis()
            true
        } catch (e: Exception) {
            recorder?.release()
            recorder = null
            false
        }
    }

    /**
     * Stop recording and emit the voice event. Called from UI.
     */
    fun stopRecording() {
        try {
            recorder?.stop()
        } catch (_: Exception) {}
        recorder?.release()
        recorder = null

        val file = outputFile ?: return
        if (!file.exists() || file.length() == 0L) return

        val durationMs = System.currentTimeMillis() - startTime

        // The audio file will be uploaded via REST API /audio/{userId}.
        // Emit the metadata event; upload happens separately.
        pipeline.offer(Event(
            timestamp = Instant.now().toString(),
            eventType = "mobile.voice",
            rawData = JSONObject().apply {
                put("duration_s", durationMs / 1000.0)
                put("format", "aac")
                put("file_size_bytes", file.length())
                put("sample_rate_hz", 16000)
                put("audio_url", "") // filled after upload
            }.toString()
        ))
    }

    /**
     * Get the audio file for upload.
     */
    fun getAudioFile(): File? = outputFile

    override fun start() {
        // Voice input is on-demand, not continuous.
        // startRecording/stopRecording are called from UI.
    }

    override fun stop() {
        try {
            recorder?.stop()
            recorder?.release()
            recorder = null
        } catch (_: Exception) {}
    }
}
