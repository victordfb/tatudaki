package com.tatudaki.store.bff.web.security

import jakarta.servlet.http.HttpServletRequest
import jakarta.servlet.http.HttpServletResponse
import org.springframework.security.authentication.LockedException
import org.springframework.security.core.AuthenticationException
import org.springframework.security.web.authentication.AuthenticationFailureHandler

class AdminLoginFailureHandler(private val loginPath: String) : AuthenticationFailureHandler {
    override fun onAuthenticationFailure(
        request: HttpServletRequest,
        response: HttpServletResponse,
        exception: AuthenticationException,
    ) {
        val query = if (exception is LockedException) "locked" else "error"
        response.sendRedirect(request.contextPath + loginPath + "?" + query)
    }
}
