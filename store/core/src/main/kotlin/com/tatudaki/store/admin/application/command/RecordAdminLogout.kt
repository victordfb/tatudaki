package com.tatudaki.store.admin.application.command

import com.tatudaki.store.sharedkernel.application.AdminCommand

data class RecordAdminLogoutCommand(
    override val actor: String,
    override val reason: String? = null,
) : AdminCommand<Unit>
