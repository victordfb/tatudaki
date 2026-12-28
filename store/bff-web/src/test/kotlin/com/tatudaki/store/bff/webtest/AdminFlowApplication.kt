package com.tatudaki.store.bff.webtest

import com.tatudaki.store.admin.application.handler.AuthenticateAdminHandler
import com.tatudaki.store.admin.application.handler.ListAuditEntriesHandler
import com.tatudaki.store.admin.application.handler.RecordAdminLogoutHandler
import com.tatudaki.store.admin.domain.AuditEntry
import com.tatudaki.store.admin.domain.AuditLog
import com.tatudaki.store.admin.domain.AuditRecord
import com.tatudaki.store.admin.domain.AuditRecorder
import com.tatudaki.store.admin.domain.LoginAttempt
import com.tatudaki.store.admin.infrastructure.AdminConfiguration
import com.tatudaki.store.bff.web.config.BffWebConfiguration
import com.tatudaki.store.sharedkernel.domain.Clock
import com.tatudaki.store.sharedkernel.infrastructure.FakeClock
import java.time.Instant
import java.util.concurrent.CopyOnWriteArrayList
import org.springframework.boot.SpringBootConfiguration
import org.springframework.boot.autoconfigure.EnableAutoConfiguration
import org.springframework.context.annotation.Bean
import org.springframework.context.annotation.ComponentScan
import org.springframework.context.annotation.Import

class InMemoryAudit : AuditRecorder, AuditLog {
    val entries = CopyOnWriteArrayList<AuditEntry>()

    @Volatile var failOnRecord: RuntimeException? = null

    override fun record(entry: AuditEntry) {
        failOnRecord?.let { throw it }
        entries += entry
    }

    override fun latest(limit: Int): List<AuditRecord> = entries.mapIndexed { i, e ->
        AuditRecord(i + 1L, e.occurredAt, e.actor, e.action, e.subjectType, e.subjectId, e.outcome, null, null, e.reason)
    }.reversed().take(limit)

    override fun loginAttemptsAfter(after: Instant): List<LoginAttempt> =
        entries.filter { it.action == "admin.login" && it.occurredAt > after }.map { LoginAttempt(it.occurredAt, it.outcome) }
}

@SpringBootConfiguration
@EnableAutoConfiguration(
    excludeName = [
        "org.springframework.boot.jdbc.autoconfigure.DataSourceAutoConfiguration",
        "org.springframework.boot.jdbc.autoconfigure.DataSourceTransactionManagerAutoConfiguration",
        "org.springframework.boot.hibernate.autoconfigure.HibernateJpaAutoConfiguration",
        "org.springframework.boot.data.jpa.autoconfigure.JpaRepositoriesAutoConfiguration",
        "org.springframework.boot.flyway.autoconfigure.FlywayAutoConfiguration",
        "org.springframework.boot.sql.autoconfigure.init.SqlInitializationAutoConfiguration",
    ],
)
@ComponentScan("com.tatudaki.store.bff.web")
@Import(
    BffWebConfiguration::class,
    AdminConfiguration::class,
    AuthenticateAdminHandler::class,
    RecordAdminLogoutHandler::class,
    ListAuditEntriesHandler::class,
)
class AdminFlowApplication {
    @Bean
    fun inMemoryAudit(): InMemoryAudit = InMemoryAudit()

    @Bean
    fun flowClock(): FakeClock = FakeClock(Instant.parse("2026-05-01T12:00:00Z"))

    @Bean
    fun clock(clock: FakeClock): Clock = clock
}
