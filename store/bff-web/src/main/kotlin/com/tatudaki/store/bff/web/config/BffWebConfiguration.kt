package com.tatudaki.store.bff.web.config

import com.tatudaki.store.bff.web.error.HtmxErrorViewResolver
import com.tatudaki.store.bff.web.feature.WebFeatures
import com.tatudaki.store.bff.web.format.PtBrFormat
import java.util.Locale
import org.springframework.boot.autoconfigure.web.WebProperties
import org.springframework.boot.webmvc.autoconfigure.error.DefaultErrorViewResolver
import org.springframework.boot.webmvc.autoconfigure.error.ErrorViewResolver
import org.springframework.context.ApplicationContext
import org.springframework.context.MessageSource
import org.springframework.context.annotation.Bean
import org.springframework.context.annotation.Configuration
import org.springframework.context.support.ResourceBundleMessageSource
import org.springframework.core.env.Environment
import org.springframework.web.servlet.LocaleResolver
import org.springframework.web.servlet.i18n.FixedLocaleResolver

@Configuration(proxyBeanMethods = false)
class BffWebConfiguration {
    @Bean
    fun messageSource(): MessageSource = ResourceBundleMessageSource().apply {
        setBasename("i18n/web")
        setDefaultEncoding("UTF-8")
        setFallbackToSystemLocale(false)
        setUseCodeAsDefaultMessage(false)
    }

    @Bean
    fun localeResolver(): LocaleResolver = FixedLocaleResolver(PT_BR)

    @Bean("format")
    fun format(): PtBrFormat = PtBrFormat()

    @Bean("features")
    fun features(environment: Environment): WebFeatures = WebFeatures(environment)

    @Bean
    fun errorViewResolver(context: ApplicationContext, webProperties: WebProperties): ErrorViewResolver =
        HtmxErrorViewResolver(DefaultErrorViewResolver(context, webProperties.resources))

    companion object {
        val PT_BR: Locale = Locale.forLanguageTag("pt-BR")
    }
}
