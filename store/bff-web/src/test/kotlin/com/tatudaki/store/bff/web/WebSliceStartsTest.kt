package com.tatudaki.store.bff.web

import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get

@WebMvcTest(properties = ["spring.web.resources.chain.enabled=true"])
class WebSliceStartsTest {
    @Autowired
    lateinit var mvc: MockMvc

    @Test
    fun `the slice starts without Docker and renders the home page in pt-BR`() {
        val response = mvc.perform(get("/").header("Accept-Language", "en-US")).andReturn().response
        response.status shouldBe 200
        response.contentType shouldBe "text/html;charset=UTF-8"
        response.contentAsString shouldContain "<title>TatuDaki</title>"
        response.contentAsString shouldContain "R$ 9.499,00"
    }
}
