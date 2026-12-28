package com.tatudaki.store.admin.application.handler

import arrow.core.Either
import arrow.core.left
import arrow.core.right
import com.tatudaki.store.admin.application.query.AuditEntryView
import com.tatudaki.store.admin.application.query.ListAuditEntriesQuery
import com.tatudaki.store.admin.domain.AuditLog
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.sharedkernel.application.QueryHandler
import org.springframework.stereotype.Component
import org.springframework.transaction.annotation.Transactional

@Component
class ListAuditEntriesHandler(private val log: AuditLog) : QueryHandler<ListAuditEntriesQuery, List<AuditEntryView>> {
    @Transactional(readOnly = true)
    override suspend fun handle(request: ListAuditEntriesQuery): Either<AppError, List<AuditEntryView>> {
        if (request.limit !in 1..ListAuditEntriesQuery.MAX_LIMIT) {
            return AppError.Invalid("limit must be between 1 and ${ListAuditEntriesQuery.MAX_LIMIT}").left()
        }
        return log.latest(request.limit).map {
            AuditEntryView(
                occurredAt = it.occurredAt,
                actor = it.actor,
                action = it.action,
                subject = listOfNotNull(it.subjectType, it.subjectId).joinToString(":"),
                outcome = it.outcome.name,
                before = it.beforeJson,
                after = it.afterJson,
                reason = it.reason,
            )
        }.right()
    }
}
