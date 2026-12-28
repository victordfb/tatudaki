package com.tatudaki.store.app

import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import io.kotest.matchers.string.shouldStartWith
import java.io.ByteArrayInputStream
import org.junit.jupiter.api.Test
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder
import org.springframework.security.crypto.factory.PasswordEncoderFactories

class HashAdminPasswordTest {
    private fun stdin(text: String) = ByteArrayInputStream(text.toByteArray(Charsets.UTF_8))

    @Test
    fun `the printed hash is accepted by the delegating encoder and by plain bcrypt once unprefixed`() {
        val hash = hashPassword("s3cret-Pass!")
        hash shouldStartWith "{bcrypt}\$2a\$12\$"
        PasswordEncoderFactories.createDelegatingPasswordEncoder().matches("s3cret-Pass!", hash) shouldBe true
        BCryptPasswordEncoder().matches("s3cret-Pass!", hash.removePrefix("{bcrypt}")) shouldBe true
        BCryptPasswordEncoder().matches("other", hash.removePrefix("{bcrypt}")) shouldBe false
    }

    @Test
    fun `the hash is a single line with no trailing whitespace`() {
        val hash = hashPassword("x")
        hash shouldBe hash.trim()
        hash.contains('\n') shouldBe false
        hash.contains('\r') shouldBe false
    }

    @Test
    fun `reading without a console takes the first stdin line and strips LF and CRLF`() {
        readPassword(null, stdin("s3cret-Pass!\n")) shouldBe "s3cret-Pass!"
        readPassword(null, stdin("s3cret-Pass!\r\n")) shouldBe "s3cret-Pass!"
        readPassword(null, stdin("s3cret-Pass!")) shouldBe "s3cret-Pass!"
        readPassword(null, stdin("first\nsecond\n")) shouldBe "first"
    }

    @Test
    fun `empty stdin yields no password`() {
        readPassword(null, stdin("")) shouldBe null
        readPassword(null, stdin("\n")) shouldBe ""
    }

    @Test
    fun `passwords with spaces and unicode are kept verbatim`() {
        readPassword(null, stdin("  pa ss ção  \n")) shouldBe "  pa ss ção  "
    }

    @Test
    fun `hashing is salted`() {
        (hashPassword("same") == hashPassword("same")) shouldBe false
    }

    @Test
    fun `the bcrypt limit is counted in bytes`() {
        isTooLongForBcrypt("a".repeat(72)) shouldBe false
        isTooLongForBcrypt("a".repeat(73)) shouldBe true
        isTooLongForBcrypt("é".repeat(36)) shouldBe false
        isTooLongForBcrypt("é".repeat(37)) shouldBe true
        isTooLongForBcrypt("") shouldBe false
    }

    @Test
    fun `the too long message is a single clean line without stack trace text`() {
        PASSWORD_TOO_LONG_MESSAGE shouldBe PASSWORD_TOO_LONG_MESSAGE.trim()
        PASSWORD_TOO_LONG_MESSAGE.contains('\n') shouldBe false
        PASSWORD_TOO_LONG_MESSAGE shouldContain "72"
        listOf("Exception", "\tat ", "Caused by", "kotlin.", "java.").forEach { PASSWORD_TOO_LONG_MESSAGE shouldNotContain it }
    }

    @Test
    fun `main rejects a too long password on stderr with exit code 1 and prints no hash`() {
        val javaBin = java.io.File(System.getProperty("java.home"), "bin/java").path
        val process = ProcessBuilder(javaBin, "-cp", System.getProperty("java.class.path"), "com.tatudaki.store.app.HashAdminPasswordKt")
            .redirectErrorStream(false)
            .start()
        process.outputStream.use { it.write(("a".repeat(73) + "\n").toByteArray()) }
        val out = process.inputStream.bufferedReader().readText()
        val err = process.errorStream.bufferedReader().readText()
        process.waitFor() shouldBe 1
        out shouldBe ""
        err.trim() shouldBe PASSWORD_TOO_LONG_MESSAGE
    }
}
