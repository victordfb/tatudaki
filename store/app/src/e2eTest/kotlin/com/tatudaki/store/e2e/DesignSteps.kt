package com.tatudaki.store.e2e

import com.microsoft.playwright.Locator
import com.microsoft.playwright.Page
import com.microsoft.playwright.options.LoadState
import com.microsoft.playwright.options.WaitForSelectorState
import io.cucumber.java.en.Then
import io.cucumber.java.en.When
import io.kotest.matchers.shouldBe
import java.nio.file.Files
import java.nio.file.Path

class DesignSteps {
    private val promptSelector = "section[aria-labelledby='cep-prompt-title']"
    private val screenshots: Path = Path.of("build", "design-screenshots")

    private val page: Page get() = StoreWorld.page

    private fun activeElementId(): String =
        page.evaluate("document.activeElement ? document.activeElement.id : ''") as String

    private fun focusIsInside(selector: String): Boolean =
        page.evaluate(
            "s => !!(document.activeElement && document.activeElement.closest(s))",
            selector,
        ) as Boolean

    private fun tabUntil(limit: Int, reached: () -> Boolean): Boolean {
        repeat(limit) {
            page.keyboard().press("Tab")
            if (reached()) return true
        }
        return false
    }

    @When("I open the design page {string} at {int} px wide")
    fun iOpenTheDesignPage(path: String, width: Int) {
        StoreWorld.viewportWidth = width
        page.setViewportSize(width, 800)
        page.navigate(StoreRuntime.baseUrl + path)
        page.waitForLoadState(LoadState.NETWORKIDLE)
        page.waitForFunction(
            "Array.from(document.querySelectorAll('[x-data]')).every(e => e._x_dataStack)",
        )
    }

    @Then("axe finds no accessibility violations")
    fun axeFindsNoViolations() {
        Axe.violations(page, StoreRuntime.baseUrl) shouldBe emptyList()
    }

    @Then("every request of the page was same-origin")
    fun everyRequestWasSameOrigin() {
        val foreign = StoreWorld.requests.filter {
            !it.startsWith(StoreRuntime.baseUrl) && !it.startsWith("data:") && !it.startsWith("blob:")
        }
        foreign shouldBe emptyList()
        StoreWorld.failedRequests shouldBe emptyList()
    }

    @Then("I save a screenshot named {string}")
    fun iSaveAScreenshot(name: String) {
        Files.createDirectories(screenshots)
        val target = screenshots.resolve("$name-${StoreWorld.viewportWidth}.png")
        page.screenshot(Page.ScreenshotOptions().setPath(target).setFullPage(true))
        (Files.size(target) > 0) shouldBe true
    }

    @Then("the CEP prompt is visible")
    fun thePromptIsVisible() {
        val prompt = page.locator(promptSelector)
        runCatching {
            prompt.waitFor(
                Locator.WaitForOptions().setState(WaitForSelectorState.VISIBLE).setTimeout(5000.0),
            )
        }
        prompt.isVisible shouldBe true
    }

    @Then("the CEP prompt is hidden")
    fun thePromptIsHidden() {
        val prompt = page.locator(promptSelector)
        runCatching {
            prompt.waitFor(
                Locator.WaitForOptions().setState(WaitForSelectorState.HIDDEN).setTimeout(5000.0),
            )
        }
        prompt.isVisible shouldBe false
    }

    @When("I press Tab until the focus is inside the CEP prompt")
    fun iTabIntoThePrompt() {
        tabUntil(40) { focusIsInside(promptSelector) } shouldBe true
    }

    @When("I press Escape")
    fun iPressEscape() {
        page.keyboard().press("Escape")
    }

    @When("I activate the button {string} with the keyboard")
    fun iActivateTheButton(label: String) {
        val button = page.locator("$promptSelector button", Page.LocatorOptions().setHasText(label))
        button.focus()
        page.keyboard().press("Enter")
    }

    @When("I click the CEP indicator")
    fun iClickTheIndicator() {
        page.locator("#cep-indicator").click()
    }

    @Then("the focus is on the element {string}")
    fun theFocusIsOn(id: String) {
        runCatching {
            page.waitForFunction(
                "id => document.activeElement && document.activeElement.id === id",
                id,
                Page.WaitForFunctionOptions().setTimeout(5000.0),
            )
        }
        activeElementId() shouldBe id
    }

    @When("I press Tab until the focus is on the element {string}")
    fun iTabUntilFocusOn(id: String) {
        tabUntil(60) { activeElementId() == id } shouldBe true
    }

    @Then("the checkbox {string} is not ticked")
    fun theCheckboxIsNotTicked(id: String) {
        page.locator("#$id").isChecked shouldBe false
    }

    @When("I press Space")
    fun iPressSpace() {
        page.keyboard().press("Space")
    }

    @Then("the checkbox {string} is ticked")
    fun theCheckboxIsTicked(id: String) {
        page.locator("#$id").isChecked shouldBe true
    }
}
