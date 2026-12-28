package com.tatudaki.store.bff.web.design

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.doubles.plusOrMinus
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test

class ContrastTest {
    private data class ColorPair(val foreground: String, val background: String, val minimum: Double)

    private val tokens = Contrast.tokens(ModuleFiles.text(ModuleFiles.appCss))

    private fun text(background: String, vararg foregrounds: String) =
        foregrounds.map { ColorPair(it, background, 4.5) }

    private val documented: List<ColorPair> = listOf(
        text("paper", "ink-900", "ink-700", "ink-600", "shell-700"),
        text("surface", "ink-900", "ink-600", "shell-700"),
        text("sand-100", "ink-600", "shell-700", "ink-900"),
        text("shell-100", "ink-600", "shell-800", "ink-900"),
        text("shell-700", "surface"),
        text("shell-800", "surface"),
        text("pix-700", "surface"),
        text("pix-50", "pix-700", "pix-800", "ink-900"),
        text("danger-50", "danger-700", "danger-800", "ink-900"),
        text("danger-700", "surface"),
        text("warn-50", "warn-900", "ink-900"),
        text("info-50", "info-800", "ink-900"),
        text("ink-900", "surface", "sand-200"),
        listOf(
            ColorPair("edge", "surface", 3.0),
            ColorPair("edge", "paper", 3.0),
            ColorPair("edge", "sand-100", 3.0),
            ColorPair("shell-700", "paper", 3.0),
            ColorPair("warn-edge", "warn-50", 3.0),
        ),
    ).flatten()

    private val usedByFragments: List<ColorPair> = listOf(
        ColorPair("pix-700", "paper", 4.5),
        ColorPair("pix-800", "surface", 4.5),
        ColorPair("danger-700", "surface", 4.5),
        ColorPair("ink-700", "surface", 4.5),
        ColorPair("ink-700", "sand-100", 4.5),
        ColorPair("shell-800", "surface", 4.5),
        ColorPair("surface", "ink-700", 4.5),
        ColorPair("shell-700", "shell-100", 4.5),
        ColorPair("surface", "shell-700", 4.5),
        ColorPair("shell-800", "paper", 4.5),
        ColorPair("pix-800", "pix-50", 4.5),
        ColorPair("edge", "surface", 3.0),
        ColorPair("shell-700", "surface", 3.0),
        ColorPair("pix-700", "pix-50", 3.0),
        ColorPair("danger-700", "danger-50", 3.0),
        ColorPair("info-800", "info-50", 3.0),
    )

    private fun ratio(pair: ColorPair): Double {
        val foreground = tokens[pair.foreground] ?: error("Missing token ${pair.foreground}")
        val background = tokens[pair.background] ?: error("Missing token ${pair.background}")
        return Contrast.ratio(foreground, background)
    }

    @Test
    fun `black on white is 21 and a colour on itself is 1`() {
        Contrast.ratio("#000000", "#FFFFFF") shouldBe (21.0 plusOrMinus 0.001)
        Contrast.ratio("#7C3A12", "#7C3A12") shouldBe (1.0 plusOrMinus 0.001)
        Contrast.ratio("#FFFFFF", "#000000") shouldBe (21.0 plusOrMinus 0.001)
    }

    @Test
    fun `the helper rejects a malformed hex colour`() {
        shouldThrow<IllegalArgumentException> { Contrast.luminance("#FFF") }
    }

    @Test
    fun `every documented pair of the plan is present in the token set`() {
        documented.forEach {
            (tokens[it.foreground] != null) shouldBe true
            (tokens[it.background] != null) shouldBe true
        }
    }

    @Test
    fun `every documented pair meets its WCAG AA minimum`() {
        val failures = documented.filter { ratio(it) < it.minimum }
            .map { "${it.foreground} on ${it.background}: ${"%.2f".format(ratio(it))} < ${it.minimum}" }
        failures shouldBe emptyList()
    }

    @Test
    fun `every pair the fragments actually use meets its minimum`() {
        val failures = usedByFragments.filter { ratio(it) < it.minimum }
            .map { "${it.foreground} on ${it.background}: ${"%.2f".format(ratio(it))} < ${it.minimum}" }
        failures shouldBe emptyList()
    }

    @Test
    fun `the ratios published in the plan match the recomputed values`() {
        val expected = mapOf(
            ColorPair("ink-900", "paper", 4.5) to 15.99,
            ColorPair("ink-900", "surface", 4.5) to 16.94,
            ColorPair("ink-700", "paper", 4.5) to 9.64,
            ColorPair("ink-600", "paper", 4.5) to 7.13,
            ColorPair("ink-600", "surface", 4.5) to 7.56,
            ColorPair("ink-600", "sand-100", 4.5) to 6.23,
            ColorPair("ink-600", "shell-100", 4.5) to 6.20,
            ColorPair("surface", "shell-700", 4.5) to 8.50,
            ColorPair("surface", "shell-800", 4.5) to 11.52,
            ColorPair("shell-700", "paper", 4.5) to 8.02,
            ColorPair("shell-700", "surface", 4.5) to 8.50,
            ColorPair("shell-700", "sand-100", 4.5) to 7.01,
            ColorPair("shell-800", "shell-100", 4.5) to 9.45,
            ColorPair("surface", "pix-700", 4.5) to 6.61,
            ColorPair("pix-700", "pix-50", 4.5) to 5.83,
            ColorPair("pix-800", "pix-50", 4.5) to 7.97,
            ColorPair("danger-700", "danger-50", 4.5) to 7.14,
            ColorPair("danger-800", "danger-50", 4.5) to 9.06,
            ColorPair("surface", "danger-700", 4.5) to 8.15,
            ColorPair("warn-900", "warn-50", 4.5) to 8.15,
            ColorPair("info-800", "info-50", 4.5) to 7.94,
            ColorPair("ink-900", "pix-50", 4.5) to 14.93,
            ColorPair("ink-900", "warn-50", 4.5) to 15.36,
            ColorPair("ink-900", "danger-50", 4.5) to 14.83,
            ColorPair("ink-900", "info-50", 4.5) to 14.84,
            ColorPair("ink-900", "shell-100", 4.5) to 13.90,
            ColorPair("ink-900", "sand-100", 4.5) to 13.97,
            ColorPair("surface", "ink-900", 4.5) to 16.94,
            ColorPair("sand-200", "ink-900", 4.5) to 12.55,
            ColorPair("edge", "surface", 3.0) to 4.09,
            ColorPair("edge", "paper", 3.0) to 3.86,
            ColorPair("edge", "sand-100", 3.0) to 3.37,
            ColorPair("warn-edge", "warn-50", 3.0) to 4.03,
        )
        expected.forEach { (pair, value) -> ratio(pair) shouldBe (value plusOrMinus 0.011) }
    }

    @Test
    fun `DESIGN md publishes the recomputed ratios`() {
        val doc = ModuleFiles.text(ModuleFiles.designDoc)
        val pairs = listOf(
            ColorPair("ink-900", "paper", 4.5),
            ColorPair("ink-900", "surface", 4.5),
            ColorPair("surface", "shell-700", 4.5),
            ColorPair("surface", "shell-800", 4.5),
            ColorPair("pix-700", "pix-50", 4.5),
            ColorPair("edge", "paper", 3.0),
            ColorPair("warn-edge", "warn-50", 3.0),
        )
        pairs.forEach { doc shouldContain "%.2f".format(ratio(it)) }
    }
}
