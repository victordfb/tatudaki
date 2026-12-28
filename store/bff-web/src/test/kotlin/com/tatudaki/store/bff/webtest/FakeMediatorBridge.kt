package com.tatudaki.store.bff.webtest

import arrow.core.Either
import arrow.core.left
import arrow.core.right
import com.tatudaki.store.admin.application.command.ADMIN_INVALID_MESSAGE
import com.tatudaki.store.admin.application.command.AuthenticateAdminCommand
import com.tatudaki.store.admin.application.command.AuthenticatedAdmin
import com.tatudaki.store.admin.application.command.RecordAdminLogoutCommand
import com.tatudaki.store.admin.application.query.AuditEntryView
import com.tatudaki.store.admin.application.query.ListAuditEntriesQuery
import com.tatudaki.store.bff.web.security.MediatorBridge
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.sharedkernel.application.Command
import com.tatudaki.store.sharedkernel.application.Query
import com.trendyol.kediatr.Mediator
import java.util.concurrent.CopyOnWriteArrayList
import org.springframework.beans.factory.support.DefaultListableBeanFactory
import org.springframework.context.annotation.Bean
import org.springframework.context.annotation.Configuration
import org.springframework.context.annotation.Primary

class FakeMediatorBridge : MediatorBridge(DefaultListableBeanFactory().getBeanProvider(Mediator::class.java)) {
    val sent = CopyOnWriteArrayList<Any>()
    var authenticate: (AuthenticateAdminCommand) -> Either<AppError, AuthenticatedAdmin> =
        { AppError.Invalid(ADMIN_INVALID_MESSAGE).left() }
    var audit: (ListAuditEntriesQuery) -> Either<AppError, List<AuditEntryView>> = { emptyList<AuditEntryView>().right() }
    var logout: (RecordAdminLogoutCommand) -> Either<AppError, Unit> = { Unit.right() }

    fun reset() {
        sent.clear()
        authenticate = { AppError.Invalid(ADMIN_INVALID_MESSAGE).left() }
        audit = { emptyList<AuditEntryView>().right() }
        logout = { Unit.right() }
    }

    @Suppress("UNCHECKED_CAST")
    override fun <V> send(command: Command<V>): Either<AppError, V> {
        sent += command
        return when (command) {
            is AuthenticateAdminCommand -> authenticate(command)
            is RecordAdminLogoutCommand -> logout(command)
            else -> error("unexpected command $command")
        } as Either<AppError, V>
    }

    @Suppress("UNCHECKED_CAST")
    override fun <V> ask(query: Query<V>): Either<AppError, V> {
        sent += query
        return when (query) {
            is ListAuditEntriesQuery -> audit(query)
            else -> error("unexpected query $query")
        } as Either<AppError, V>
    }
}

@Configuration(proxyBeanMethods = false)
class FakeBridgeConfiguration {
    @Bean
    @Primary
    fun fakeMediatorBridge(): FakeMediatorBridge = FakeMediatorBridge()
}
