package com.tatudaki.store.integration.infrastructure

import com.tatudaki.store.integration.domain.BaselineMarker
import jakarta.persistence.Column
import jakarta.persistence.Entity
import jakarta.persistence.Id
import jakarta.persistence.Table
import java.time.Instant

@Entity
@Table(name = "baseline_marker")
class BaselineMarkerJpaEntity(
    @Id
    var id: Short = 0,
    @Column(name = "created_at", nullable = false)
    var createdAt: Instant = Instant.EPOCH,
) {
    fun toDomain() = BaselineMarker(id, createdAt)
}
