package com.tatudaki.store.integration.infrastructure

import com.tatudaki.store.integration.domain.BaselineMarker
import com.tatudaki.store.integration.domain.BaselineMarkerRepository
import org.springframework.stereotype.Repository

@Repository
class JpaBaselineMarkerRepository(
    private val jpa: BaselineMarkerJpaRepository,
) : BaselineMarkerRepository {
    override fun find(id: Short): BaselineMarker? = jpa.findById(id).map { it.toDomain() }.orElse(null)
}
