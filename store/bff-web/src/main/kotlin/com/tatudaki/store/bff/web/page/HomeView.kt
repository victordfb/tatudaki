package com.tatudaki.store.bff.web.page

import com.tatudaki.store.bff.web.format.PtBrFormatter
import com.tatudaki.store.sharedkernel.domain.Money
import java.time.LocalDate

data class HomeView(val samplePrice: String, val sampleDate: String) {
    companion object {
        fun sample(formatter: PtBrFormatter = PtBrFormatter()) = HomeView(
            samplePrice = formatter.money(Money.of("9499.00")),
            sampleDate = formatter.date(LocalDate.of(2026, 12, 8)),
        )
    }
}
