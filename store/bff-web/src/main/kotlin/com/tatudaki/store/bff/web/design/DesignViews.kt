package com.tatudaki.store.bff.web.design

import com.tatudaki.store.bff.web.format.PtBrFormatter
import com.tatudaki.store.bff.web.page.NavItem
import com.tatudaki.store.sharedkernel.domain.Money

data class ProductCardView(
    val name: String,
    val summary: String,
    val price: String,
    val href: String,
    val deliveryMin: Int,
    val deliveryMax: Int,
    val serviceable: Boolean?,
)

private const val SAMPLE_CEP = "01310-100"
private const val DELIVERY_MIN = 10
private const val DELIVERY_MAX = 15

private fun card(
    formatter: PtBrFormatter,
    name: String,
    summary: String,
    price: String,
    serviceable: Boolean?,
) = ProductCardView(
    name = name,
    summary = summary,
    price = formatter.money(Money.of(price)),
    href = "/design/product",
    deliveryMin = DELIVERY_MIN,
    deliveryMax = DELIVERY_MAX,
    serviceable = serviceable,
)

data class HomeMockView(val cards: List<ProductCardView>, val promptAction: String) {
    companion object {
        fun sample(formatter: PtBrFormatter = PtBrFormatter()) = HomeMockView(
            cards = listOf(
                card(formatter, "PC Game Master", "Ryzen 7, 32 GB de RAM e placa de vídeo dedicada.", "9499.00", null),
                card(formatter, "PC Game Pro", "Ryzen 5, 16 GB de RAM e placa de vídeo dedicada.", "6299.00", null),
                card(formatter, "PC Trabalho", "Core i5, 16 GB de RAM e SSD de 1 TB.", "3899.00", null),
            ),
            promptAction = "/design/home",
        )
    }
}

data class ProductMockView(
    val product: ProductCardView,
    val cep: String,
    val specHeaders: List<String>,
    val specRows: List<List<String>>,
) {
    companion object {
        fun sample(formatter: PtBrFormatter = PtBrFormatter()) = ProductMockView(
            product = card(
                formatter,
                "PC Game Master",
                "Montado sob encomenda, testado e entregue na sua casa.",
                "9499.00",
                true,
            ),
            cep = SAMPLE_CEP,
            specHeaders = listOf("Peça", "Modelo"),
            specRows = listOf(
                listOf("Processador", "Ryzen 7"),
                listOf("Memória", "32 GB DDR5"),
                listOf("Armazenamento", "SSD NVMe de 2 TB"),
                listOf("Placa de vídeo", "Dedicada, 16 GB"),
                listOf("Fonte", "850 W 80 Plus Gold"),
            ),
        )
    }
}

data class CheckoutMockView(
    val product: ProductCardView,
    val cep: String,
    val total: String,
    val summaryHeaders: List<String>,
    val summaryRows: List<List<String>>,
    val rightAligned: List<Int> = listOf(1, 2),
) {
    companion object {
        fun sample(formatter: PtBrFormatter = PtBrFormatter()): CheckoutMockView {
            val product = card(formatter, "PC Game Master", "", "9499.00", true)
            return CheckoutMockView(
                product = product,
                cep = SAMPLE_CEP,
                total = product.price,
                summaryHeaders = listOf("Item", "Quantidade", "Valor"),
                summaryRows = listOf(listOf(product.name, "1", product.price)),
            )
        }
    }
}

data class ComponentGalleryView(
    val product: ProductCardView,
    val outOfAreaProduct: ProductCardView,
    val price: String,
    val tableHeaders: List<String>,
    val tableRows: List<List<String>>,
    val rightAligned: List<Int>,
    val nav: List<NavItem>,
) {
    companion object {
        fun sample(formatter: PtBrFormatter = PtBrFormatter()) = ComponentGalleryView(
            product = card(formatter, "PC Game Master", "Ryzen 7, 32 GB de RAM.", "9499.00", true),
            outOfAreaProduct = card(formatter, "PC Trabalho", "Core i5, 16 GB de RAM.", "3899.00", false),
            price = formatter.money(Money.of("9499.00")),
            tableHeaders = listOf("Pedido", "Cliente", "Total"),
            tableRows = listOf(
                listOf("1001", "Cliente de exemplo", formatter.money(Money.of("9499.00"))),
                listOf("1002", "Outro cliente", formatter.money(Money.of("3899.00"))),
            ),
            rightAligned = listOf(2),
            nav = listOf(NavItem("Pedidos", "/design/admin", current = true), NavItem("Catálogo", "/design/admin")),
        )
    }
}

data class AdminMockView(
    val nav: List<NavItem>,
    val tableHeaders: List<String>,
    val tableRows: List<List<String>>,
    val rightAligned: List<Int>,
) {
    companion object {
        fun sample(formatter: PtBrFormatter = PtBrFormatter()) = AdminMockView(
            nav = listOf(
                NavItem("Pedidos", "/design/admin", current = true),
                NavItem("Catálogo", "/design/admin"),
                NavItem("Relatórios", "/design/admin"),
            ),
            tableHeaders = listOf("Pedido", "Cliente", "Total"),
            tableRows = listOf(
                listOf("1001", "Cliente de exemplo", formatter.money(Money.of("9499.00"))),
                listOf("1002", "Outro cliente", formatter.money(Money.of("3899.00"))),
            ),
            rightAligned = listOf(2),
        )
    }
}
