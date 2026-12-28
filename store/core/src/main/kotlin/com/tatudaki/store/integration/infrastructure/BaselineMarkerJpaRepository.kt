package com.tatudaki.store.integration.infrastructure

import org.springframework.data.jpa.repository.JpaRepository

interface BaselineMarkerJpaRepository : JpaRepository<BaselineMarkerJpaEntity, Short>
