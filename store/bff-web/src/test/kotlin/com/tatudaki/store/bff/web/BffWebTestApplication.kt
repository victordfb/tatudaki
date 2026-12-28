package com.tatudaki.store.bff.web

import com.tatudaki.store.bff.web.config.BffWebConfiguration
import org.springframework.boot.SpringBootConfiguration
import org.springframework.boot.autoconfigure.EnableAutoConfiguration
import org.springframework.context.annotation.ComponentScan
import org.springframework.context.annotation.Import

@SpringBootConfiguration
@EnableAutoConfiguration
@ComponentScan("com.tatudaki.store.bff.web")
@Import(BffWebConfiguration::class)
class BffWebTestApplication
