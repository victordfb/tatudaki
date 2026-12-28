package com.tatudaki.store.bff.web.security

import com.tatudaki.store.admin.application.command.ADMIN_LOCKED_MESSAGE
import com.tatudaki.store.admin.application.command.AuthenticateAdminCommand
import org.springframework.security.authentication.AuthenticationProvider
import org.springframework.security.authentication.BadCredentialsException
import org.springframework.security.authentication.LockedException
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken
import org.springframework.security.core.Authentication
import org.springframework.security.core.authority.SimpleGrantedAuthority

class AdminAuthenticationProvider(private val bridge: MediatorBridge) : AuthenticationProvider {
    override fun authenticate(authentication: Authentication): Authentication {
        val username = authentication.name.orEmpty()
        val password = authentication.credentials?.toString().orEmpty()
        return bridge.send(AuthenticateAdminCommand(username, password)).fold(
            { error ->
                if (error.message == ADMIN_LOCKED_MESSAGE) throw LockedException(ADMIN_LOCKED_MESSAGE)
                throw BadCredentialsException("Bad credentials")
            },
            { admin ->
                UsernamePasswordAuthenticationToken.authenticated(
                    admin.username,
                    null,
                    admin.roles.map { SimpleGrantedAuthority("ROLE_$it") },
                )
            },
        )
    }

    override fun supports(authentication: Class<*>): Boolean =
        UsernamePasswordAuthenticationToken::class.java.isAssignableFrom(authentication)
}
