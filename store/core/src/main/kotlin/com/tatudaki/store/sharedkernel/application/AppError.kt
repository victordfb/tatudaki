package com.tatudaki.store.sharedkernel.application

sealed interface AppError {
    val message: String

    data class NotFound(override val message: String) : AppError

    data class Invalid(override val message: String) : AppError
}
