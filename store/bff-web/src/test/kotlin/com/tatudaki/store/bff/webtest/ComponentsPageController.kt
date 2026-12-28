package com.tatudaki.store.bff.webtest

import com.tatudaki.store.bff.web.design.ProductCardView
import com.tatudaki.store.bff.web.page.NavItem
import org.springframework.stereotype.Controller
import org.springframework.ui.Model
import org.springframework.web.bind.annotation.GetMapping

@Controller
class ComponentsPageController {
    @GetMapping("/test/components")
    fun components(model: Model): String {
        fun card(serviceable: Boolean?) =
            ProductCardView("PC Teste", "Resumo do PC", "R$ 9.499,00", "/produto", 10, 15, serviceable)
        model.addAttribute("cardServed", card(true))
        model.addAttribute("cardNotServed", card(false))
        model.addAttribute("cardUnknown", card(null))
        model.addAttribute("nav", listOf(NavItem("Pedidos", "/pedidos", true), NavItem("Catálogo", "/catalogo")))
        model.addAttribute("headers", listOf("Pedido", "Total"))
        model.addAttribute("rows", listOf(listOf("1001", "R$ 10,00"), listOf("1002", "R$ 20,00")))
        model.addAttribute("right", listOf(1))
        return "test/components"
    }
}
