package com.tatudaki.store.bff.web.error

import jakarta.servlet.http.HttpServletRequest
import org.springframework.boot.webmvc.autoconfigure.error.ErrorViewResolver
import org.springframework.http.HttpStatus
import org.springframework.web.servlet.ModelAndView

class HtmxErrorViewResolver(private val delegate: ErrorViewResolver) : ErrorViewResolver {
    override fun resolveErrorView(
        request: HttpServletRequest,
        status: HttpStatus,
        model: MutableMap<String, Any>,
    ): ModelAndView? {
        if (!request.getHeader("HX-Request").equals("true", ignoreCase = true)) {
            return delegate.resolveErrorView(request, status, model)
        }
        return ModelAndView("fragments/error-body :: error", status)
    }
}
