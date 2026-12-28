package com.tatudaki.store.bff.webtest

import com.tatudaki.store.bff.web.feature.ConditionalOnWebFeature
import org.springframework.stereotype.Component

@Component
@ConditionalOnWebFeature("sample")
class SampleComponent

@Component
@ConditionalOnWebFeature("Bad Name")
class BadNameComponent

@Component
@ConditionalOnWebFeature("")
class BlankNameComponent
