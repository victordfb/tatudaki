package com.tatudaki.store.config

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
import com.tatudaki.store.sharedkernel.infrastructure.SaoPauloClock
import java.time.Instant
import java.util.concurrent.CopyOnWriteArrayList
import org.springframework.boot.SpringBootConfiguration
import org.springframework.boot.autoconfigure.EnableAutoConfiguration
import org.springframework.context.annotation.Bean
import org.springframework.context.annotation.ComponentScan
import org.springframework.context.annotation.Import

class MemoryAudit : AuditRecorder, AuditLog {
    val entries = CopyOnWriteArrayList<AuditEntry>()

    override fun record(entry: AuditEntry) {
        entries += entry
    }

    override fun latest(limit: Int): List<AuditRecord> = emptyList()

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
class AdminServerApplication {
    @Bean
    fun memoryAudit(): MemoryAudit = MemoryAudit()

    @Bean
    fun clock(): SaoPauloClock = SaoPauloClock()
}
