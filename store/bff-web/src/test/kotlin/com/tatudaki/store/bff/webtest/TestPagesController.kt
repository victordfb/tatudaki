package com.tatudaki.store.bff.webtest

import com.tatudaki.store.bff.web.error.AppErrorStatus
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.sharedkernel.domain.Money
import org.springframework.stereotype.Controller
import org.springframework.ui.Model
import org.springframework.web.bind.annotation.GetMapping
import org.springframework.web.bind.annotation.RequestParam

@Controller
class TestPagesController {
    @GetMapping("/test/storefront")
    fun storefront() = "test/storefront-page"

    @GetMapping("/test/untitled")
    fun untitled() = "test/untitled-page"

    @GetMapping("/test/admin")
    fun admin() = "test/admin-page"

    @GetMapping("/test/money")
    fun money(@RequestParam(required = false) price: String?, model: Model): String {
        model.addAttribute("price", price?.let { Money.of(it) })
        return "test/money"
    }

    @GetMapping("/test/feature")
    fun feature() = "test/feature"

    @GetMapping("/test/boom")
    fun boom(): String = throw RuntimeException("secret")

    @GetMapping("/test/not-found")
    fun notFound(): String = throw AppErrorStatus.exception(AppError.NotFound("secret"))

    @GetMapping("/test/invalid")
    fun invalid(): String = throw AppErrorStatus.exception(AppError.Invalid("secret"))
}
