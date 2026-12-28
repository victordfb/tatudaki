package com.tatudaki.store.auditfixtures

import arrow.core.Either
import arrow.core.right
import com.tatudaki.store.admin.domain.AuditEntry
import com.tatudaki.store.admin.domain.AuditRecorder
import com.tatudaki.store.sharedkernel.application.AdminCommand
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.sharedkernel.application.CommandHandler
import com.tatudaki.store.sharedkernel.domain.Clock
import org.springframework.jdbc.core.JdbcTemplate
import org.springframework.stereotype.Component
import org.springframework.transaction.annotation.Transactional

data class RenameThing(
    val id: String,
    val newName: String,
    val failAfterAudit: Boolean = false,
    override val actor: String = "admin",
    override val reason: String? = "typo",
) : AdminCommand<Unit>

@Component
class RenameThingHandler(
    private val audit: AuditRecorder,
    private val jdbc: JdbcTemplate,
    private val clock: Clock,
) : CommandHandler<RenameThing, Unit> {
    @Transactional
    override suspend fun handle(request: RenameThing): Either<AppError, Unit> {
        jdbc.update("update qa_thing set name = ? where id = ?", request.newName, request.id)
        audit.record(
            AuditEntry(
                occurredAt = clock.now(),
                actor = request.actor,
                action = "catalog.rename",
                subjectType = "thing",
                subjectId = request.id,
                before = mapOf("name" to "old"),
                after = mapOf("name" to request.newName),
                reason = request.reason,
            ),
        )
        if (request.failAfterAudit) throw IllegalStateException("boom after audit")
        return Unit.right()
    }
}
