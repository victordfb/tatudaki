package com.tatudaki.store.e2e

import com.microsoft.playwright.Page

object StoreWorld {
    lateinit var page: Page
    val failedRequests = mutableListOf<String>()
    val requests = mutableListOf<String>()
    var viewportWidth: Int = 1280

    fun reset() {
        failedRequests.clear()
        requests.clear()
        viewportWidth = 1280
    }
}
