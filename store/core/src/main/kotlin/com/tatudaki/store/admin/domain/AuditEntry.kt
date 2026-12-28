package com.tatudaki.store.admin.domain

import java.time.Instant

enum class AuditOutcome { SUCCESS, FAILURE, DENIED }

data class AuditEntry(
    val occurredAt: Instant,
    val actor: String,
    val action: String,
    val subjectType: String,
    val subjectId: String? = null,
    val outcome: AuditOutcome = AuditOutcome.SUCCESS,
    val before: Map<String, Any?>? = null,
    val after: Map<String, Any?>? = null,
    val reason: String? = null,
) {
    init {
        require(actor.isNotBlank()) { "actor must not be blank" }
        require(action.isNotBlank()) { "action must not be blank" }
        require(subjectType.isNotBlank()) { "subjectType must not be blank" }
        listOfNotNull(before, after).forEach { state ->
            val offending = state.keys.firstOrNull { SECRET_KEY.containsMatchIn(it) }
            require(offending == null) { "audit state must not hold secret-looking key '$offending'" }
        }
    }

    companion object {
        const val ANONYMOUS = "anonymous"
        private val SECRET_KEY = Regex("password|secret|token|hash|credential", RegexOption.IGNORE_CASE)
    }
}

data class AuditRecord(
    val id: Long,
    val occurredAt: Instant,
    val actor: String,
    val action: String,
    val subjectType: String,
    val subjectId: String?,
    val outcome: AuditOutcome,
    val beforeJson: String?,
    val afterJson: String?,
    val reason: String?,
)

interface AuditRecorder {
    fun record(entry: AuditEntry)
}

interface AuditLog {
    fun latest(limit: Int): List<AuditRecord>

    /**
     * SUCCESS and FAILURE admin logins strictly after [after], oldest first (DENIED rows are not
     * returned). Must run in the same transaction as the attempt it guards: implementations
     * serialize concurrent login attempts until that transaction ends.
     */
    fun loginAttemptsAfter(after: Instant): List<LoginAttempt>
}

data class LoginAttempt(val occurredAt: Instant, val outcome: AuditOutcome)
