package com.zendo.app.viewmodel

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.zendo.app.data.Event
import com.zendo.app.data.EventRepository
import com.zendo.app.data.WsClient
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import java.time.LocalDate

class MainViewModel(application: Application) : AndroidViewModel(application) {
    private val userId = "default"
    private val serverUrl = "ws://10.0.2.2:8765" // Emulator -> host

    val repository = EventRepository(application, userId)
    val ws = WsClient(serverUrl, userId)

    private val _currentDate = MutableStateFlow(LocalDate.now())
    val currentDate: StateFlow<LocalDate> = _currentDate

    private val _viewMode = MutableStateFlow(ViewMode.TIMELINE)
    val viewMode: StateFlow<ViewMode> = _viewMode

    private val _summary = MutableStateFlow<String?>(null)
    val summary: StateFlow<String?> = _summary

    private val _connected = MutableStateFlow(false)
    val connected: StateFlow<Boolean> = _connected

    private val _voiceActive = MutableStateFlow(false)
    val voiceActive: StateFlow<Boolean> = _voiceActive

    init {
        viewModelScope.launch {
            ws.incoming.receiveAsFlow().collect { msg ->
                repository.processIncoming(msg)
                // After processing, reload current day
                repository.loadDay(_currentDate.value)
            }
        }
        ws.connect()
        loadDay(LocalDate.now())
    }

    fun loadDay(date: LocalDate) {
        _currentDate.value = date
        _summary.value = null
        viewModelScope.launch {
            repository.loadDay(date)
        }
    }

    fun toggleView() {
        _viewMode.value = when (_viewMode.value) {
            ViewMode.TIMELINE -> ViewMode.SUMMARY
            ViewMode.SUMMARY -> ViewMode.TIMELINE
        }
    }

    fun setVoiceActive(active: Boolean) {
        _voiceActive.value = active
    }

    enum class ViewMode { TIMELINE, SUMMARY }
}
