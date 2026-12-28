package com.tatudaki.store.admin.application.command

import com.tatudaki.store.sharedkernel.application.Command

data class AuthenticateAdminCommand(val username: String, val password: String) :
    Command<AuthenticatedAdmin> {
    override fun toString(): String = "AuthenticateAdminCommand(username=$username, password=***)"
}

data class AuthenticatedAdmin(val username: String, val roles: Set<String>)

const val ADMIN_LOCKED_MESSAGE = "Muitas tentativas. Tente novamente em alguns minutos."
const val ADMIN_INVALID_MESSAGE = "Usuário ou senha inválidos."
