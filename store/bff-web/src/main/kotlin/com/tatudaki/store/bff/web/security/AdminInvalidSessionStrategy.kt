package com.tatudaki.store.bff.web.security

import jakarta.servlet.http.Cookie
import jakarta.servlet.http.HttpServletRequest
import jakarta.servlet.http.HttpServletResponse
import org.springframework.security.web.session.InvalidSessionStrategy

class AdminInvalidSessionStrategy(
    private val cookieName: String,
    private val loginPath: String,
    private val entryPoint: HtmxAwareEntryPoint,
) : InvalidSessionStrategy {
    override fun onInvalidSessionDetected(request: HttpServletRequest, response: HttpServletResponse) {
        response.addCookie(Cookie(cookieName, null).apply {
            maxAge = 0
            path = request.contextPath.ifEmpty { "/" }
        })
        if (HtmxAwareEntryPoint.isHtmx(request)) {
            entryPoint.respondHtmx(response)
        } else {
            response.sendRedirect(request.contextPath + loginPath + "?expired")
        }
    }
}
