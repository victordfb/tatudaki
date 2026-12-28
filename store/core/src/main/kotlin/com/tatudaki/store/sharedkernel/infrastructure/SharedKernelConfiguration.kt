package com.tatudaki.store.sharedkernel.infrastructure

import com.tatudaki.store.sharedkernel.domain.Clock
import org.springframework.context.annotation.Bean
import org.springframework.context.annotation.Configuration

@Configuration
class SharedKernelConfiguration {
    @Bean
    fun clock(): Clock = SaoPauloClock()
}
