package com.tatudaki.store.integration.domain

interface BaselineMarkerRepository {
    fun find(id: Short): BaselineMarker?
}
