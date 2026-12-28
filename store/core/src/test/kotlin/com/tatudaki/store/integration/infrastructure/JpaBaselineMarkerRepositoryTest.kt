package com.tatudaki.store.integration.infrastructure

import com.tatudaki.store.integration.domain.BaselineMarkerRepository
import com.tatudaki.store.support.CoreTestApplication
import com.tatudaki.store.support.PostgresIntegrationTest
import io.kotest.matchers.shouldBe
import io.kotest.matchers.shouldNotBe
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.test.context.SpringBootTest

@SpringBootTest(
    classes = [CoreTestApplication::class],
    properties = ["spring.jpa.hibernate.ddl-auto=validate", "spring.jpa.open-in-view=false", "spring.flyway.enabled=true"],
)
class JpaBaselineMarkerRepositoryTest : PostgresIntegrationTest() {
    @Autowired
    lateinit var repository: BaselineMarkerRepository

    @Test
    fun `reads the marker inserted by the baseline migration`() {
        val marker = repository.find(1)
        marker shouldNotBe null
        marker!!.id shouldBe 1.toShort()
        marker.createdAt shouldNotBe null
    }

    @Test
    fun `returns null for an unknown id`() {
        repository.find(42) shouldBe null
    }
}
