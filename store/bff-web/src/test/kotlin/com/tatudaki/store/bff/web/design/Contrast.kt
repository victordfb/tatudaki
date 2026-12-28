package com.tatudaki.store.bff.web.design

import java.nio.file.Files
import java.nio.file.Path
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow

object Contrast {
    private val colorToken = Regex("""--color-([a-z0-9-]+):\s*#([0-9A-Fa-f]{6})\s*;""")

    fun tokens(css: String): Map<String, String> =
        colorToken.findAll(css).associate { it.groupValues[1] to "#" + it.groupValues[2].uppercase() }

    fun luminance(hex: String): Double {
        val digits = hex.removePrefix("#")
        require(digits.length == 6) { "Expected a 6 digit hex colour: $hex" }
        val channels = (0..2).map { digits.substring(it * 2, it * 2 + 2).toInt(16) / 255.0 }
        val linear = channels.map { if (it <= 0.03928) it / 12.92 else ((it + 0.055) / 1.055).pow(2.4) }
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
    }

    fun ratio(first: String, second: String): Double {
        val a = luminance(first)
        val b = luminance(second)
        return (max(a, b) + 0.05) / (min(a, b) + 0.05)
    }
}

object ModuleFiles {
    val module: Path = Path.of("").toAbsolutePath()
    val repositoryRoot: Path = module.resolve("../..").normalize()
    val appCss: Path = module.resolve("src/main/tailwind/app.css")
    val templates: Path = module.resolve("src/main/resources/templates")
    val webProperties: Path = module.resolve("src/main/resources/i18n/web.properties")
    val designDoc: Path = module.resolve("DESIGN.md")

    fun text(path: Path): String = Files.readString(path)

    fun templateFiles(subdirectory: String? = null): List<Path> {
        val root = if (subdirectory == null) templates else templates.resolve(subdirectory)
        return Files.walk(root).use { stream ->
            stream.filter { Files.isRegularFile(it) && it.toString().endsWith(".html") }.sorted().toList()
        }
    }
}
