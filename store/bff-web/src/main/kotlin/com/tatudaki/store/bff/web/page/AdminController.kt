package com.tatudaki.store.bff.web.page

import com.tatudaki.store.admin.application.query.ListAuditEntriesQuery
import com.tatudaki.store.bff.web.error.AppErrorStatus
import com.tatudaki.store.bff.web.security.MediatorBridge
import java.security.Principal
import org.springframework.stereotype.Controller
import org.springframework.ui.Model
import org.springframework.web.bind.annotation.GetMapping

@Controller
class AdminController(private val bridge: MediatorBridge) {
    @GetMapping("/admin")
    fun index(principal: Principal, model: Model): String {
        model.addAttribute("username", principal.name)
        return "admin/index"
    }

    @GetMapping("/admin/audit")
    fun audit(principal: Principal, model: Model): String {
        val entries = bridge.ask(ListAuditEntriesQuery()).fold({ throw AppErrorStatus.exception(it) }, { it })
        model.addAttribute("username", principal.name)
        model.addAttribute("entries", entries)
        return "admin/audit"
    }
}
