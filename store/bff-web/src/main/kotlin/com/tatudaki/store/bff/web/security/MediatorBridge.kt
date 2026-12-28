package com.tatudaki.store.bff.web.security

import arrow.core.Either
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.sharedkernel.application.Command
import com.tatudaki.store.sharedkernel.application.Query
import com.trendyol.kediatr.Mediator
import kotlinx.coroutines.runBlocking
import org.springframework.beans.factory.ObjectProvider
import org.springframework.stereotype.Component

@Component
class MediatorBridge(private val mediator: ObjectProvider<Mediator>) {
    fun <V> send(command: Command<V>): Either<AppError, V> = runBlocking { mediator.getObject().send(command) }

    fun <V> ask(query: Query<V>): Either<AppError, V> = runBlocking { mediator.getObject().send(query) }
}
