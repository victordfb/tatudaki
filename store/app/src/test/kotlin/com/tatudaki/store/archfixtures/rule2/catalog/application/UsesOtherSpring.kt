package com.tatudaki.store.archfixtures.rule2.catalog.application

class UsesOtherSpring {
    fun blank(value: String?) = org.springframework.util.StringUtils.hasText(value)
}
