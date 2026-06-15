package com.zendo.app.collectors

import kotlinx.coroutines.flow.SharedFlow

interface EventCollector {
    val name: String
    fun start()
    fun stop()
}
