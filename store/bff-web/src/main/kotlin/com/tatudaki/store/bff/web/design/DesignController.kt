package com.tatudaki.store.bff.web.design

import org.springframework.context.annotation.Profile
import org.springframework.stereotype.Controller
import org.springframework.ui.Model
import org.springframework.web.bind.annotation.GetMapping
import org.springframework.web.bind.annotation.RequestMapping

@Controller
@Profile("dev")
@RequestMapping("/design")
class DesignController {
    @GetMapping("")
    fun index() = "design/index"

    @GetMapping("/home")
    fun home(model: Model): String {
        model.addAttribute("view", HomeMockView.sample())
        return "design/home"
    }

    @GetMapping("/product")
    fun product(model: Model): String {
        model.addAttribute("view", ProductMockView.sample())
        return "design/product"
    }

    @GetMapping("/checkout")
    fun checkout(model: Model): String {
        model.addAttribute("view", CheckoutMockView.sample())
        return "design/checkout"
    }

    @GetMapping("/components")
    fun components(model: Model): String {
        model.addAttribute("view", ComponentGalleryView.sample())
        return "design/components"
    }

    @GetMapping("/admin")
    fun admin(model: Model): String {
        model.addAttribute("view", AdminMockView.sample())
        return "design/admin"
    }
}
