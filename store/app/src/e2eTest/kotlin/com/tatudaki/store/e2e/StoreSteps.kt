package com.tatudaki.store.e2e

import com.microsoft.playwright.options.LoadState
import io.cucumber.java.en.Given
import io.cucumber.java.en.Then
import io.cucumber.java.en.When
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import java.net.URI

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

    @Then("I am on the path {string}")
    fun iAmOnThePath(path: String) {
        StoreWorld.page.waitForLoadState(LoadState.NETWORKIDLE)
        URI(StoreWorld.page.url()).path shouldBe path
    }

    @When("I sign in as the admin")
    fun iSignInAsTheAdmin() = signIn(StoreRuntime.ADMIN_USERNAME, StoreRuntime.ADMIN_PASSWORD)

    @When("I sign in as the admin with a wrong password")
    fun iSignInWithAWrongPassword() = signIn(StoreRuntime.ADMIN_USERNAME, "definitely-wrong")

    @When("I sign in as {string} with a wrong password")
    fun iSignInAsWithAWrongPassword(username: String) = signIn(username, "definitely-wrong")

    @When("I press {string}")
    fun iPress(label: String) {
        StoreWorld.page.getByRole(com.microsoft.playwright.options.AriaRole.BUTTON, com.microsoft.playwright.Page.GetByRoleOptions().setName(label)).click()
        StoreWorld.page.waitForLoadState(LoadState.NETWORKIDLE)
    }

    @Then("I see the text {string}")
    fun iSeeTheText(text: String) {
        StoreWorld.page.content() shouldContain text
    }

    private fun signIn(username: String, password: String) {
        StoreWorld.page.navigate(StoreRuntime.baseUrl + "/admin/login")
        StoreWorld.page.fill("#username", username)
        StoreWorld.page.fill("#password", password)
        StoreWorld.page.click("button[type=submit]")
        StoreWorld.page.waitForLoadState(LoadState.NETWORKIDLE)
    }
}
