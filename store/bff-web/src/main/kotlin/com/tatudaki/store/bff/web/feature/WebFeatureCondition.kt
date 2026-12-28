package com.tatudaki.store.bff.web.feature

import org.springframework.context.annotation.Condition
import org.springframework.context.annotation.ConditionContext
import org.springframework.core.type.AnnotatedTypeMetadata

class WebFeatureCondition : Condition {
    override fun matches(context: ConditionContext, metadata: AnnotatedTypeMetadata): Boolean {
        val attributes = metadata.getAnnotationAttributes(ConditionalOnWebFeature::class.java.name)
            ?: return false
        val name = attributes["value"] as String
        return context.environment.getProperty(WebFeatureName.property(name), Boolean::class.java, false)
    }
}
