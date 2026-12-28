package com.tatudaki.store.admin.support

import com.tatudaki.store.admin.domain.AdminAccount
import com.tatudaki.store.admin.domain.AdminAccountProvider
import com.tatudaki.store.admin.domain.AdminRole
import com.tatudaki.store.admin.domain.AuditEntry
import com.tatudaki.store.admin.domain.AuditLog
import com.tatudaki.store.admin.domain.AuditRecord
import com.tatudaki.store.admin.domain.AuditRecorder
import com.tatudaki.store.admin.domain.LoginAttempt
import com.tatudaki.store.admin.domain.PasswordVerifier
import java.time.Instant

class InMemoryAuditLog : AuditRecorder, AuditLog {
    val entries = mutableListOf<AuditEntry>()
    var failOnRecord: RuntimeException? = null

    override fun record(entry: AuditEntry) {
        failOnRecord?.let { throw it }
        entries += entry
    }

    override fun latest(limit: Int): List<AuditRecord> = entries
        .mapIndexed { index, entry -> index to entry }
        .sortedWith(compareByDescending<Pair<Int, AuditEntry>> { it.second.occurredAt }.thenByDescending { it.first })
        .take(limit)
        .map { (index, entry) ->
            AuditRecord(
                id = index + 1L,
                occurredAt = entry.occurredAt,
                actor = entry.actor,
                action = entry.action,
                subjectType = entry.subjectType,
                subjectId = entry.subjectId,
                outcome = entry.outcome,
                beforeJson = entry.before?.toString(),
                afterJson = entry.after?.toString(),
                reason = entry.reason,
            )
        }

    override fun loginAttemptsAfter(after: Instant): List<LoginAttempt> = entries
        .filter { it.action == "admin.login" && it.occurredAt > after }
        .map { LoginAttempt(it.occurredAt, it.outcome) }
}

class FixedAccountProvider(private val account: AdminAccount?) : AdminAccountProvider {
    override fun find(): AdminAccount? = account
}

class RecordingVerifier : PasswordVerifier {
    val matchCalls = mutableListOf<Pair<String, String>>()
    var dummyCalls = 0

    override fun matches(raw: String, hash: String): Boolean {
        matchCalls += raw to hash
        return hash == "hash:$raw"
    }

    override fun dummyVerify(raw: String) {
        dummyCalls++
    }
}

fun adminAccount(username: String = "admin", password: String = "correct-horse") =
    AdminAccount(username, "hash:$password", AdminRole.entries.toSet())
