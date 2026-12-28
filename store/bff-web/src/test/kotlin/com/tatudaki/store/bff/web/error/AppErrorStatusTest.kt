package com.tatudaki.store.bff.web.error

import com.tatudaki.store.sharedkernel.application.AppError
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Test
import org.springframework.http.HttpStatus

class AppErrorStatusTest {
    @Test
    fun `not found maps to 404`() {
        AppErrorStatus.of(AppError.NotFound("x")) shouldBe HttpStatus.NOT_FOUND
        AppErrorStatus.exception(AppError.NotFound("x")).statusCode shouldBe HttpStatus.NOT_FOUND
    }

    @Test
    fun `invalid maps to 400`() {
        AppErrorStatus.of(AppError.Invalid("x")) shouldBe HttpStatus.BAD_REQUEST
        AppErrorStatus.exception(AppError.Invalid("x")).statusCode shouldBe HttpStatus.BAD_REQUEST
    }
}
