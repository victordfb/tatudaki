package com.tatudaki.store.arch

import com.tngtech.archunit.core.domain.JavaClasses
import com.tngtech.archunit.core.importer.ClassFileImporter
import com.tngtech.archunit.core.importer.ImportOption
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.collections.shouldContain
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import org.junit.jupiter.api.Test

class AdminAuditRuleTest {
    private val real = ClassFileImporter().withImportOption(ImportOption.DoNotIncludeTests()).importPackages(StoreArchRules.ROOT)

    private fun fixture(name: String): JavaClasses = ClassFileImporter().importPackages("com.tatudaki.store.archfixtures.$name")

    @Test
    fun `every real AdminCommand handler depends on AuditRecorder`() {
        AdminAuditArchRules.adminCommandHandlersRecordAudit().check(real)
    }

    @Test
    fun `the rule is not vacuous on the real code since the logout handler is an AdminCommand handler`() {
        val handlers = real.filter { AdminAuditArchRules.isAdminCommandHandler().test(it) }.map { it.simpleName }
        handlers shouldContain "RecordAdminLogoutHandler"
    }

    @Test
    fun `the login handler is not an AdminCommand handler because the caller is not yet known`() {
        val handlers = real.filter { AdminAuditArchRules.isAdminCommandHandler().test(it) }.map { it.simpleName }
        (handlers.contains("AuthenticateAdminHandler")) shouldBe false
    }

    @Test
    fun `a handler of an AdminCommand without the recorder fails the rule`() {
        val message = shouldThrow<AssertionError> {
            AdminAuditArchRules.adminCommandHandlersRecordAudit().check(fixture("rule6"))
        }.message!!
        message shouldContain AdminAuditArchRules.ADMIN_HANDLERS_RECORD_AUDIT
        message shouldContain "UnauditedRenameHandler"
        message shouldContain "does not depend on AuditRecorder"
    }

    @Test
    fun `a handler that depends on the recorder passes and plain commands are ignored`() {
        AdminAuditArchRules.adminCommandHandlersRecordAudit().check(fixture("rule6ok"))
        val message = shouldThrow<AssertionError> {
            AdminAuditArchRules.adminCommandHandlersRecordAudit().check(fixture("rule6"))
        }.message!!
        message shouldNotContain "PlainCommandHandler"
        message shouldNotContain "AuditedRenameHandler"
    }
}
