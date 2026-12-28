package com.tatudaki.store.app

import org.springframework.boot.autoconfigure.SpringBootApplication
import org.springframework.boot.persistence.autoconfigure.EntityScan
import org.springframework.boot.runApplication
import org.springframework.data.jpa.repository.config.EnableJpaRepositories

@SpringBootApplication(scanBasePackages = ["com.tatudaki.store"])
@EntityScan("com.tatudaki.store")
@EnableJpaRepositories("com.tatudaki.store")
class StoreApplication

fun main(args: Array<String>) {
    runApplication<StoreApplication>(*args)
}
