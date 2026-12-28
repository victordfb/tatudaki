package com.tatudaki.store.admin.infrastructure

import com.tatudaki.store.admin.domain.PasswordVerifier
import org.springframework.security.crypto.factory.PasswordEncoderFactories
import org.springframework.security.crypto.password.PasswordEncoder

class BCryptPasswordVerifier(
    private val encoder: PasswordEncoder = PasswordEncoderFactories.createDelegatingPasswordEncoder(),
) : PasswordVerifier {
    private val dummyHash: String by lazy { BCryptHasher.hash(DUMMY_PASSWORD) }

    override fun matches(raw: String, hash: String): Boolean = try {
        encoder.matches(raw, normalise(hash))
    } catch (_: IllegalArgumentException) {
        false
    }

    override fun dummyVerify(raw: String) {
        encoder.matches(raw, dummyHash)
    }

    private fun normalise(hash: String): String = if (hash.startsWith("{")) hash else "{bcrypt}$hash"

    private companion object {
        const val DUMMY_PASSWORD = "dummy-password-for-timing"
    }
}
