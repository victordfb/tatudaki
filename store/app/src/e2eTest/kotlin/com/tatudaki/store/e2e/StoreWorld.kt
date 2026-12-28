package com.tatudaki.store.e2e

import com.microsoft.playwright.Page

object StoreWorld {
    lateinit var page: Page
    val failedRequests = mutableListOf<String>()

    fun reset() = failedRequests.clear()
}
