package com.tatudaki.store.admin.domain

interface AdminAccountProvider {
    fun find(): AdminAccount?
}

interface PasswordVerifier {
    fun matches(raw: String, hash: String): Boolean

    fun dummyVerify(raw: String)
}
