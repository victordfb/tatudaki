package com.tatudaki.store.bff.web.format

import com.tatudaki.store.bff.webtest.TestPagesController
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest
import org.springframework.context.annotation.Import
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get

@WebMvcTest
@Import(TestPagesController::class)
class FormatTemplateSliceTest {
    @Autowired
    lateinit var mvc: MockMvc

    private fun html(path: String) = mvc.perform(get(path)).andReturn().response.contentAsString

    @Test
    fun `money renders in a template through the format bean`() {
        html("/test/money?price=9499.00") shouldContain """<p id="price">R$ 9.499,00</p>"""
    }

    @Test
    fun `negative and null money render in a template`() {
        html("/test/money?price=-10.00") shouldContain """<p id="price">-R$ 10,00</p>"""
        html("/test/money") shouldContain """<p id="price">—</p>"""
    }
}
