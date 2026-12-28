package com.tatudaki.store.admin.domain

data class AdminAccount(
    val username: String,
    val passwordHash: String,
    val roles: Set<AdminRole>,
) {
    override fun toString(): String = "AdminAccount(username=$username, roles=$roles)"
}
