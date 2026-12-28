package com.tatudaki.store.archfixtures.rule6ok.catalog.application

import arrow.core.Either
import arrow.core.right
import com.tatudaki.store.admin.domain.AuditEntry
import com.tatudaki.store.admin.domain.AuditRecorder
import com.tatudaki.store.sharedkernel.application.AdminCommand
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.sharedkernel.application.Command
import com.tatudaki.store.sharedkernel.application.CommandHandler
import java.time.Instant

data class AuditedRename(override val actor: String, override val reason: String?) : AdminCommand<Unit>

class AuditedRenameHandler(private val audit: AuditRecorder) : CommandHandler<AuditedRename, Unit> {
    override suspend fun handle(request: AuditedRename): Either<AppError, Unit> {
        audit.record(AuditEntry(Instant.EPOCH, request.actor, "catalog.rename", "thing"))
        return Unit.right()
    }
}

data class PlainCommand(val name: String) : Command<Unit>

class PlainCommandHandler : CommandHandler<PlainCommand, Unit> {
    override suspend fun handle(request: PlainCommand): Either<AppError, Unit> = Unit.right()
}
