package com.tatudaki.store.sharedkernel.application

import arrow.core.Either
import com.trendyol.kediatr.Request
import com.trendyol.kediatr.RequestHandler

interface Command<out V> : Request<Either<AppError, V>>

interface Query<out V> : Request<Either<AppError, V>>

interface CommandHandler<C : Command<V>, V> : RequestHandler<C, Either<AppError, V>>

interface QueryHandler<Q : Query<V>, V> : RequestHandler<Q, Either<AppError, V>>

interface AdminCommand<out V> : Command<V> {
    val actor: String
    val reason: String?
}
