package com.tatudaki.store.bff.web.security

import org.springframework.context.annotation.Bean
import org.springframework.context.annotation.Configuration
import org.springframework.core.annotation.Order
import org.springframework.security.authentication.AuthenticationManager
import org.springframework.security.authentication.ProviderManager
import org.springframework.security.config.annotation.web.builders.HttpSecurity
import org.springframework.security.config.annotation.web.invoke
import org.springframework.security.config.http.SessionCreationPolicy
import org.springframework.security.web.SecurityFilterChain

@Configuration(proxyBeanMethods = false)
class AdminSecurityConfiguration {
    @Bean
    fun adminAuthenticationManager(bridge: MediatorBridge): AuthenticationManager =
        ProviderManager(AdminAuthenticationProvider(bridge))

    @Bean
    @Order(1)
    fun adminFilterChain(
        http: HttpSecurity,
        authenticationManager: AuthenticationManager,
        logoutAudit: AdminLogoutAuditHandler,
    ): SecurityFilterChain {
        val entryPoint = HtmxAwareEntryPoint(LOGIN_PATH)
        http.authenticationManager(authenticationManager)
        http {
            securityMatcher("/admin/**")
            authorizeHttpRequests {
                authorize(LOGIN_PATH, permitAll)
                authorize(anyRequest, hasAnyRole("CATALOG_ADMIN", "PRICING_APPROVER"))
            }
            formLogin {
                loginPage = LOGIN_PATH
                loginProcessingUrl = LOGIN_PATH
                authenticationFailureHandler = AdminLoginFailureHandler(LOGIN_PATH)
                defaultSuccessUrl("/admin", false)
            }
            logout {
                logoutUrl = "/admin/logout"
                addLogoutHandler(logoutAudit)
                logoutSuccessUrl = "$LOGIN_PATH?logout"
                invalidateHttpSession = true
                deleteCookies(SESSION_COOKIE)
            }
            sessionManagement {
                sessionCreationPolicy = SessionCreationPolicy.IF_REQUIRED
                sessionFixation { changeSessionId() }
                invalidSessionStrategy = AdminInvalidSessionStrategy(SESSION_COOKIE, LOGIN_PATH, entryPoint)
            }
            exceptionHandling { authenticationEntryPoint = entryPoint }
            requestCache { requestCache = adminRequestCache() }
            csrf { }
        }
        return http.build()
    }

    @Bean
    @Order(2)
    fun publicFilterChain(http: HttpSecurity): SecurityFilterChain {
        http {
            securityMatcher("/**")
            authorizeHttpRequests { authorize(anyRequest, permitAll) }
            sessionManagement { sessionCreationPolicy = SessionCreationPolicy.STATELESS }
            // No public mutating endpoint exists yet; the first public form (M6) must enable CSRF here.
            csrf { disable() }
            requestCache { requestCache = org.springframework.security.web.savedrequest.NullRequestCache() }
        }
        return http.build()
    }

    private fun adminRequestCache() = org.springframework.security.web.savedrequest.HttpSessionRequestCache().apply {
        setRequestMatcher { request ->
            request.method == "GET" &&
                !HtmxAwareEntryPoint.isHtmx(request) &&
                request.getHeader("X-Requested-With") != "XMLHttpRequest"
        }
    }

    companion object {
        const val LOGIN_PATH = "/admin/login"
        const val SESSION_COOKIE = "TATUDAKI_SESSION"
    }
}
