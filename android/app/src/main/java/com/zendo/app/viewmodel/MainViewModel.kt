package com.zendo.app.viewmodel

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.zendo.app.config.AppConfig
import com.zendo.app.data.Event
import com.zendo.app.data.AppDatabase
import com.zendo.app.data.EventRepository
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import java.time.LocalDate

class MainViewModel(application: Application) : AndroidViewModel(application) {
    private val db = AppDatabase.get(application)
    private val dao = db.eventDao()
    val repository = EventRepository(application, AppConfig.USER_ID)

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

    private val _events = MutableStateFlow<List<Event>>(emptyList())
    val events: StateFlow<List<Event>> = _events

    init {
        loadDay(LocalDate.now())
    }

    fun loadDay(date: LocalDate) {
        _currentDate.value = date
        _summary.value = null
        viewModelScope.launch {
            repository.loadDay(date)
            _events.value = repository.events.value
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

    fun setConnected(c: Boolean) {
        _connected.value = c
    }

    enum class ViewMode { TIMELINE, SUMMARY }
}
