package com.tatudaki.store.e2e

import com.microsoft.playwright.Browser
import com.microsoft.playwright.Playwright
import com.tatudaki.store.support.DockerGuard
import io.cucumber.java.After
import io.cucumber.java.Before
import org.opentest4j.TestAbortedException

class PlaywrightHooks {
    private var playwright: Playwright? = null
    private var browser: Browser? = null

    @Before
    fun openBrowser() {
        val available = DockerGuard.dockerAvailable()
        DockerGuard.problem(DockerGuard.requireDocker(), available)?.let { throw IllegalStateException(it) }
        if (!available) throw TestAbortedException("No Docker daemon: the E2E suite is skipped")
        StoreWorld.reset()
        val options = Playwright.CreateOptions().setEnv(mapOf("PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD" to "1"))
        val created = Playwright.create(options)
        playwright = created
        val launched = created.chromium().launch()
        browser = launched
        val page = launched.newPage()
        page.onRequest { StoreWorld.requests += it.url() }
        page.onRequestFailed { StoreWorld.failedRequests += "${it.method()} ${it.url()}: ${it.failure()}" }
        StoreWorld.page = page
    }

    @After
    fun closeBrowser() {
        browser?.close()
        playwright?.close()
    }
}
