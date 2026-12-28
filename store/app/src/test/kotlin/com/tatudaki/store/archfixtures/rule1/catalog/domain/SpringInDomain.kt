package com.tatudaki.store.archfixtures.rule1.catalog.domain

class SpringInDomain {
    fun blank(value: String?) = org.springframework.util.StringUtils.hasText(value)
}
