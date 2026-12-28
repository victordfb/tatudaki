package com.tatudaki.store.admin.infrastructure

import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder

object BCryptHasher {
    const val COST = 12

    fun hash(raw: String): String = "{bcrypt}" + BCryptPasswordEncoder(COST).encode(raw)
}
