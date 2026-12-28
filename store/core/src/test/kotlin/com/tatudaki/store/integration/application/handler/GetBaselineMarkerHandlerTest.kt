package com.tatudaki.store.integration.application.handler

import arrow.core.left
import arrow.core.right
import com.tatudaki.store.integration.application.query.BaselineMarkerView
import com.tatudaki.store.integration.application.query.GetBaselineMarker
import com.tatudaki.store.integration.domain.BaselineMarker
import com.tatudaki.store.integration.domain.BaselineMarkerRepository
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.support.runSuspend
import io.kotest.matchers.shouldBe
import java.time.Instant
import org.junit.jupiter.api.Test

class GetBaselineMarkerHandlerTest {
    private val createdAt = Instant.parse("2026-01-01T00:00:00Z")

    private class FakeRepository(private val markers: Map<Short, BaselineMarker>) : BaselineMarkerRepository {
        override fun find(id: Short): BaselineMarker? = markers[id]
    }

    private val handler = GetBaselineMarkerHandler(FakeRepository(mapOf(1.toShort() to BaselineMarker(1, createdAt))))

    @Test
    fun `returns the view when the marker exists`() {
        runSuspend { handler.handle(GetBaselineMarker(1)) } shouldBe BaselineMarkerView(1, createdAt).right()
    }

    @Test
    fun `defaults to marker one`() {
        GetBaselineMarker().id shouldBe 1.toShort()
        runSuspend { handler.handle(GetBaselineMarker()) } shouldBe BaselineMarkerView(1, createdAt).right()
    }

    @Test
    fun `returns NotFound as a value instead of throwing`() {
        runSuspend { handler.handle(GetBaselineMarker(7)) } shouldBe AppError.NotFound("Baseline marker 7 not found").left()
    }
}
