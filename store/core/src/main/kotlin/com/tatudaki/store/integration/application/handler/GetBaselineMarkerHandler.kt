package com.tatudaki.store.integration.application.handler

import arrow.core.Either
import arrow.core.left
import arrow.core.right
import com.tatudaki.store.integration.application.query.BaselineMarkerView
import com.tatudaki.store.integration.application.query.GetBaselineMarker
import com.tatudaki.store.integration.domain.BaselineMarkerRepository
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.sharedkernel.application.QueryHandler
import org.springframework.stereotype.Component
import org.springframework.transaction.annotation.Transactional

@Component
class GetBaselineMarkerHandler(
    private val markers: BaselineMarkerRepository,
) : QueryHandler<GetBaselineMarker, BaselineMarkerView> {
    @Transactional(readOnly = true)
    override suspend fun handle(request: GetBaselineMarker): Either<AppError, BaselineMarkerView> {
        val marker = markers.find(request.id)
            ?: return AppError.NotFound("Baseline marker ${request.id} not found").left()
        return BaselineMarkerView(marker.id, marker.createdAt).right()
    }
}
