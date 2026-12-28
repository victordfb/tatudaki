package com.tatudaki.store.bff.web.error

import com.tatudaki.store.sharedkernel.application.AppError
import org.springframework.http.HttpStatus
import org.springframework.web.server.ResponseStatusException

object AppErrorStatus {
    fun of(error: AppError): HttpStatus = when (error) {
        is AppError.NotFound -> HttpStatus.NOT_FOUND
        is AppError.Invalid -> HttpStatus.BAD_REQUEST
    }

    fun exception(error: AppError): ResponseStatusException = ResponseStatusException(of(error))
}
