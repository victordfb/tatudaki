package com.tatudaki.store.bff.web.page

import io.kotest.matchers.shouldBe
import java.util.Locale
import org.junit.jupiter.api.Test

class HomeViewTest {
    @Test
    fun `sample view is formatted in pt-BR whatever the default locale`() {
        val previous = Locale.getDefault()
        Locale.setDefault(Locale.US)
        try {
            val view = HomeView.sample()
            view.samplePrice shouldBe "R$ 9.499,00"
            view.sampleDate shouldBe "08/12/2026"
        } finally {
            Locale.setDefault(previous)
        }
    }
}
