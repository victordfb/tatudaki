package com.tatudaki.store.e2e

import com.microsoft.playwright.options.LoadState
import io.cucumber.java.en.Given
import io.cucumber.java.en.Then
import io.cucumber.java.en.When
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.shouldBe

class StoreSteps {
    @Given("the store is running")
    fun theStoreIsRunning() {
        StoreRuntime.baseUrl
    }

    @When("I open {string}")
    fun iOpen(path: String) {
        StoreWorld.page.navigate(StoreRuntime.baseUrl + path)
        StoreWorld.page.waitForLoadState(LoadState.NETWORKIDLE)
    }

    @Then("I see the layout title {string}")
    fun iSeeTheLayoutTitle(title: String) {
        StoreWorld.page.title() shouldBe title
    }

    @Then("no network request failed")
    fun noNetworkRequestFailed() {
        StoreWorld.failedRequests.shouldBeEmpty()
    }
}
