package com.tatudaki.store.support

import org.springframework.boot.SpringBootConfiguration
import org.springframework.boot.autoconfigure.EnableAutoConfiguration
import org.springframework.boot.persistence.autoconfigure.EntityScan
import org.springframework.context.annotation.ComponentScan
import org.springframework.data.jpa.repository.config.EnableJpaRepositories

@SpringBootConfiguration
@EnableAutoConfiguration
@ComponentScan("com.tatudaki.store.integration", "com.tatudaki.store.sharedkernel")
@EntityScan("com.tatudaki.store.integration")
@EnableJpaRepositories("com.tatudaki.store.integration")
class CoreTestApplication
