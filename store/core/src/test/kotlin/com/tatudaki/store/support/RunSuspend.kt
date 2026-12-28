package com.tatudaki.store.support

import kotlin.coroutines.Continuation
import kotlin.coroutines.EmptyCoroutineContext
import kotlin.coroutines.startCoroutine
import java.util.concurrent.CompletableFuture

fun <T> runSuspend(block: suspend () -> T): T {
    val future = CompletableFuture<T>()
    block.startCoroutine(
        Continuation(EmptyCoroutineContext) { result ->
            result.onSuccess { future.complete(it) }.onFailure { future.completeExceptionally(it) }
        },
    )
    return try {
        future.get()
    } catch (e: java.util.concurrent.ExecutionException) {
        throw e.cause ?: e
    }
}
