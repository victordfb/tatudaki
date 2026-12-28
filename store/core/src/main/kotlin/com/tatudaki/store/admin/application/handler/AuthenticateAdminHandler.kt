package com.tatudaki.store.admin.application.handler

import arrow.core.Either
import arrow.core.left
import arrow.core.right
import com.tatudaki.store.admin.application.command.ADMIN_INVALID_MESSAGE
import com.tatudaki.store.admin.application.command.ADMIN_LOCKED_MESSAGE
import com.tatudaki.store.admin.application.command.AuthenticateAdminCommand
import com.tatudaki.store.admin.application.command.AuthenticatedAdmin
import com.tatudaki.store.admin.domain.AdminAccountProvider
import com.tatudaki.store.admin.domain.AuditEntry
import com.tatudaki.store.admin.domain.AuditLog
import com.tatudaki.store.admin.domain.AuditOutcome
import com.tatudaki.store.admin.domain.AuditRecorder
import com.tatudaki.store.admin.domain.LoginPolicy
import com.tatudaki.store.admin.domain.PasswordVerifier
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.sharedkernel.application.CommandHandler
import com.tatudaki.store.sharedkernel.domain.Clock
import java.time.Instant
import org.springframework.stereotype.Component
import org.springframework.transaction.annotation.Transactional

@Component
class AuthenticateAdminHandler(
    private val accounts: AdminAccountProvider,
    private val verifier: PasswordVerifier,
    private val audit: AuditRecorder,
    private val log: AuditLog,
    private val policy: LoginPolicy,
    private val clock: Clock,
) : CommandHandler<AuthenticateAdminCommand, AuthenticatedAdmin> {
    @Transactional
    override suspend fun handle(request: AuthenticateAdminCommand): Either<AppError, AuthenticatedAdmin> {
        val now = clock.now()
        val account = accounts.find()
        val actor = if (account != null && account.username == request.username) {
            account.username
        } else {
            AuditEntry.ANONYMOUS
        }

        if (isLocked(now)) {
            record(now, actor, AuditOutcome.DENIED, LOCKED_REASON)
            return AppError.Invalid(ADMIN_LOCKED_MESSAGE).left()
        }

        val authenticated = if (account != null && actor == account.username) {
            if (fitsBcrypt(request.password)) {
                verifier.matches(request.password, account.passwordHash)
            } else {
                verifier.dummyVerify(request.password)
                false
            }
        } else {
            verifier.dummyVerify(request.password)
            false
        }

        if (!authenticated || account == null) {
            record(now, actor, AuditOutcome.FAILURE, null)
            return AppError.Invalid(ADMIN_INVALID_MESSAGE).left()
        }
        record(now, account.username, AuditOutcome.SUCCESS, null)
        return AuthenticatedAdmin(account.username, account.roles.map { it.name }.toSet()).right()
    }

    private fun fitsBcrypt(password: String): Boolean =
        password.isNotEmpty() && password.toByteArray(Charsets.UTF_8).size <= MAX_PASSWORD_BYTES

    private fun isLocked(now: Instant): Boolean {
        val attempts = log.loginAttemptsAfter(now.minus(policy.window))
        val sinceSuccess = attempts.takeLastWhile { it.outcome != AuditOutcome.SUCCESS }
        return sinceSuccess.count { it.outcome == AuditOutcome.FAILURE } >= policy.maxFailures
    }

    private fun record(now: Instant, actor: String, outcome: AuditOutcome, reason: String?) {
        audit.record(
            AuditEntry(
                occurredAt = now,
                actor = actor,
                action = LOGIN_ACTION,
                subjectType = SUBJECT_TYPE,
                subjectId = actor.takeIf { it != AuditEntry.ANONYMOUS },
                outcome = outcome,
                reason = reason,
            ),
        )
    }

    companion object {
        const val LOGIN_ACTION = "admin.login"
        const val SUBJECT_TYPE = "admin_session"
        const val MAX_PASSWORD_BYTES = 72
        private const val LOCKED_REASON = "locked"
    }
}
