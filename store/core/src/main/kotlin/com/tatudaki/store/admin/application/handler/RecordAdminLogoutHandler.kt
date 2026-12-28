package com.tatudaki.store.admin.application.handler

import arrow.core.Either
import arrow.core.right
import com.tatudaki.store.admin.application.command.RecordAdminLogoutCommand
import com.tatudaki.store.admin.domain.AuditEntry
import com.tatudaki.store.admin.domain.AuditOutcome
import com.tatudaki.store.admin.domain.AuditRecorder
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.sharedkernel.application.CommandHandler
import com.tatudaki.store.sharedkernel.domain.Clock
import org.springframework.stereotype.Component
import org.springframework.transaction.annotation.Transactional

@Component
class RecordAdminLogoutHandler(
    private val audit: AuditRecorder,
    private val clock: Clock,
) : CommandHandler<RecordAdminLogoutCommand, Unit> {
    @Transactional
    override suspend fun handle(request: RecordAdminLogoutCommand): Either<AppError, Unit> {
        audit.record(
            AuditEntry(
                occurredAt = clock.now(),
                actor = request.actor,
                action = "admin.logout",
                subjectType = AuthenticateAdminHandler.SUBJECT_TYPE,
                subjectId = request.actor,
                outcome = AuditOutcome.SUCCESS,
                reason = request.reason,
            ),
        )
        return Unit.right()
    }
}
