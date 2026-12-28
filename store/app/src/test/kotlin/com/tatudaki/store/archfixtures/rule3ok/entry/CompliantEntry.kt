package com.tatudaki.store.archfixtures.rule3ok.entry

import com.tatudaki.store.integration.application.query.BaselineMarkerView
import com.tatudaki.store.integration.application.query.GetBaselineMarker
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.sharedkernel.domain.Clock
import com.tatudaki.store.sharedkernel.domain.Money
import com.trendyol.kediatr.Mediator

class CompliantEntry(val mediator: Mediator, val clock: Clock) {
    fun query() = GetBaselineMarker(1)

    fun view(): BaselineMarkerView? = null

    fun error(): AppError? = null

    fun price() = Money.ZERO
}
