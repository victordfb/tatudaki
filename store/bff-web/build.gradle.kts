import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest
import java.util.Properties
import javax.inject.Inject
import org.gradle.process.ExecOperations

plugins {
    alias(libs.plugins.kotlin.spring)
}

abstract class TailwindCompile @Inject constructor(private val exec: ExecOperations) : DefaultTask() {
    @get:Input
    abstract val version: Property<String>

    @get:InputFile
    @get:PathSensitive(PathSensitivity.RELATIVE)
    abstract val inputCss: RegularFileProperty

    @get:InputFile
    @get:PathSensitive(PathSensitivity.RELATIVE)
    abstract val checksums: RegularFileProperty

    @get:InputFiles
    @get:PathSensitive(PathSensitivity.RELATIVE)
    abstract val sources: ConfigurableFileCollection

    @get:Internal
    abstract val toolsDir: DirectoryProperty

    @get:Internal
    abstract val workingDir: DirectoryProperty

    @get:OutputDirectory
    abstract val outputDir: DirectoryProperty

    @TaskAction
    fun compile() {
        val binary = ensureBinary()
        val output = outputDir.get().asFile.resolve("static/css/app.css")
        output.parentFile.mkdirs()
        exec.exec {
            executable = binary.absolutePath
            args("-i", inputCss.get().asFile.absolutePath, "-o", output.absolutePath, "--minify")
            workingDir = this@TailwindCompile.workingDir.get().asFile
        }
    }

    private fun ensureBinary(): File {
        val asset = assetSuffix()
        val expected = Properties().also { props -> checksums.get().asFile.reader().use(props::load) }
            .getProperty(asset)
            ?: throw GradleException("No Tailwind checksum recorded for $asset")
        val binary = toolsDir.get().asFile.resolve("${version.get()}/tailwindcss-$asset")
        if (binary.isFile && sha256(binary) == expected) return binary
        val url = "https://github.com/tailwindlabs/tailwindcss/releases/download/v${version.get()}/tailwindcss-$asset"
        binary.parentFile.mkdirs()
        val partial = Files.createTempFile(binary.parentFile.toPath(), "tailwindcss", ".part")
        try {
            val client = HttpClient.newBuilder().followRedirects(HttpClient.Redirect.NORMAL).build()
            val response = client.send(
                HttpRequest.newBuilder(URI.create(url)).GET().build(),
                HttpResponse.BodyHandlers.ofFile(partial),
            )
            if (response.statusCode() != 200) {
                throw GradleException("Tailwind download failed: HTTP ${response.statusCode()} for $url")
            }
            val actual = sha256(partial.toFile())
            if (actual != expected) {
                throw GradleException("Tailwind checksum mismatch for $url: expected $expected but got $actual")
            }
            Files.move(partial, binary.toPath(), StandardCopyOption.REPLACE_EXISTING)
        } finally {
            Files.deleteIfExists(partial)
        }
        binary.setExecutable(true)
        return binary
    }

    private fun assetSuffix(): String {
        val os = System.getProperty("os.name").lowercase()
        val arch = System.getProperty("os.arch").lowercase()
        val x64 = arch == "amd64" || arch == "x86_64"
        val arm64 = arch == "aarch64" || arch == "arm64"
        return when {
            os.contains("mac") && arm64 -> "macos-arm64"
            os.contains("mac") && x64 -> "macos-x64"
            os.contains("linux") && arm64 -> "linux-arm64"
            os.contains("linux") && x64 -> "linux-x64"
            os.contains("windows") && x64 -> "windows-x64.exe"
            else -> throw GradleException("Unsupported platform for the Tailwind CLI: os.name=$os os.arch=$arch")
        }
    }

    private fun sha256(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(8192)
            while (true) {
                val read = input.read(buffer)
                if (read < 0) break
                digest.update(buffer, 0, read)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }
}

dependencies {
    api(project(":core"))
    implementation(libs.spring.boot.starter.webmvc)
    implementation(libs.spring.boot.starter.thymeleaf)
    implementation(libs.spring.boot.starter.security)
    implementation(libs.kotlinx.coroutines.core)
    implementation(libs.thymeleaf.layout.dialect)
    implementation(libs.webjars.locator.lite)
    runtimeOnly(libs.webjars.htmx)
    runtimeOnly(libs.webjars.alpinejs)

    testImplementation(libs.spring.boot.starter.test)
    testImplementation(libs.spring.boot.starter.webmvc.test)
    testImplementation(libs.spring.boot.starter.thymeleaf.test)
    testImplementation(libs.spring.boot.starter.security.test)
    testImplementation(libs.kotest.assertions.core)
    testImplementation(libs.kotlinx.coroutines.core)
    testRuntimeOnly("org.junit.platform:junit-platform-launcher")
}

val compileTailwind = tasks.register<TailwindCompile>("compileTailwind") {
    group = "build"
    description = "Compiles src/main/tailwind/app.css with the checksum-verified Tailwind standalone CLI."
    version = libs.versions.tailwind
    inputCss = layout.projectDirectory.file("src/main/tailwind/app.css")
    checksums = layout.projectDirectory.file("tailwind-checksums.properties")
    sources.from(
        layout.projectDirectory.dir("src/main/resources/templates"),
        layout.projectDirectory.dir("src/main/kotlin"),
    )
    toolsDir = layout.buildDirectory.dir("tools/tailwind")
    workingDir = layout.projectDirectory.dir("src/main/tailwind")
    outputDir = layout.buildDirectory.dir("generated/tailwind")
}

sourceSets.main {
    resources.srcDir(compileTailwind.flatMap { it.outputDir })
}
