package com.tatudaki.store.admin.infrastructure

import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldStartWith
import org.junit.jupiter.api.Test
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder

class BCryptTest {
    private val verifier = BCryptPasswordVerifier()
    private val plainHash = BCryptPasswordEncoder(4).encode("s3cret-Pass!")!!

    @Test
    fun `hasher output is delegating-prefixed bcrypt cost 12 and verifies`() {
        val hash = BCryptHasher.hash("s3cret-Pass!")
        hash shouldStartWith "{bcrypt}\$2a\$12\$"
        BCryptHasher.COST shouldBe 12
        verifier.matches("s3cret-Pass!", hash) shouldBe true
        verifier.matches("other", hash) shouldBe false
    }

    @Test
    fun `hashes of the same password differ by salt`() {
        (BCryptHasher.hash("same") == BCryptHasher.hash("same")) shouldBe false
    }

    @Test
    fun `a plain bcrypt hash without the prefix is accepted`() {
        verifier.matches("s3cret-Pass!", plainHash) shouldBe true
        verifier.matches("wrong", plainHash) shouldBe false
    }

    @Test
    fun `a prefixed hash is accepted`() {
        verifier.matches("s3cret-Pass!", "{bcrypt}$plainHash") shouldBe true
    }

    @Test
    fun `malformed or foreign hashes are a plain mismatch and never throw`() {
        verifier.matches("x", "not-a-hash") shouldBe false
        verifier.matches("x", "") shouldBe false
        verifier.matches("x", "{unknown}abc") shouldBe false
        verifier.matches("x", "{bcrypt}") shouldBe false
    }

    @Test
    fun `dummy verification does not throw and can run repeatedly`() {
        repeat(3) { verifier.dummyVerify("whatever") }
        verifier.dummyVerify("")
    }

    @Test
    fun `unicode passwords round trip`() {
        val hash = BCryptHasher.hash("sénha-ção-ü")
        verifier.matches("sénha-ção-ü", hash) shouldBe true
        verifier.matches("senha-cao-u", hash) shouldBe false
    }
}
