package com.tatudaki.store.bff.web.feature

import org.springframework.context.annotation.Conditional

@Target(AnnotationTarget.CLASS, AnnotationTarget.FUNCTION)
@Retention(AnnotationRetention.RUNTIME)
@MustBeDocumented
@Conditional(WebFeatureCondition::class)
annotation class ConditionalOnWebFeature(val value: String)
