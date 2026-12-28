package com.tatudaki.store.bff.web.security

import jakarta.servlet.http.HttpServletRequest
import jakarta.servlet.http.HttpServletResponse
import org.springframework.security.core.AuthenticationException
import org.springframework.security.web.AuthenticationEntryPoint
import org.springframework.security.web.authentication.LoginUrlAuthenticationEntryPoint

class HtmxAwareEntryPoint(private val loginPath: String) : AuthenticationEntryPoint {
    private val redirect = LoginUrlAuthenticationEntryPoint(loginPath)

    override fun commence(
        request: HttpServletRequest,
        response: HttpServletResponse,
        authException: AuthenticationException,
    ) {
        if (isHtmx(request)) {
            respondHtmx(response)
        } else {
            redirect.commence(request, response, authException)
        }
    }

    internal fun respondHtmx(response: HttpServletResponse) {
        response.status = HttpServletResponse.SC_UNAUTHORIZED
        response.setHeader("HX-Redirect", loginPath)
    }

    companion object {
        fun isHtmx(request: HttpServletRequest): Boolean = request.getHeader("HX-Request") == "true"
    }
}
