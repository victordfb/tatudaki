package com.tatudaki.store.bff.web.security

import com.tatudaki.store.admin.application.command.RecordAdminLogoutCommand
import jakarta.servlet.http.HttpServletRequest
import jakarta.servlet.http.HttpServletResponse
import org.slf4j.LoggerFactory
import org.springframework.security.core.Authentication
import org.springframework.security.web.authentication.logout.LogoutHandler
import org.springframework.stereotype.Component

@Component
class AdminLogoutAuditHandler(private val bridge: MediatorBridge) : LogoutHandler {
    override fun logout(request: HttpServletRequest, response: HttpServletResponse, authentication: Authentication?) {
        val actor = authentication?.name ?: return
        bridge.send(RecordAdminLogoutCommand(actor)).onLeft {
            log.error("Could not record admin logout: {}", it.message)
        }
    }

    private companion object {
        val log = LoggerFactory.getLogger(AdminLogoutAuditHandler::class.java)
    }
}
