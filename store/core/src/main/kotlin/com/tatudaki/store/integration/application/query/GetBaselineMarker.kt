package com.tatudaki.store.integration.application.query

import com.tatudaki.store.sharedkernel.application.Query
import java.time.Instant

data class GetBaselineMarker(val id: Short = 1) : Query<BaselineMarkerView>

data class BaselineMarkerView(val id: Short, val createdAt: Instant)
