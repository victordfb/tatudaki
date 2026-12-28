package com.tatudaki.store.bff.webtest

import com.tatudaki.store.bff.web.feature.ConditionalOnWebFeature
import org.springframework.stereotype.Controller
import org.springframework.web.bind.annotation.GetMapping
import org.springframework.web.bind.annotation.ResponseBody

@Controller
@ConditionalOnWebFeature("sample")
class SampleFeatureController {
    @GetMapping("/sample")
    @ResponseBody
    fun sample() = "sample on"
}
