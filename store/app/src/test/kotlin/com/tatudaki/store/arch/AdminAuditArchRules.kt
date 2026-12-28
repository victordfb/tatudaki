package com.tatudaki.store.arch

import com.tatudaki.store.admin.domain.AuditRecorder
import com.tatudaki.store.sharedkernel.application.AdminCommand
import com.tatudaki.store.sharedkernel.application.CommandHandler
import com.tngtech.archunit.base.DescribedPredicate
import com.tngtech.archunit.core.domain.JavaClass
import com.tngtech.archunit.lang.ArchCondition
import com.tngtech.archunit.lang.ArchRule
import com.tngtech.archunit.lang.ConditionEvents
import com.tngtech.archunit.lang.SimpleConditionEvent
import com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes

object AdminAuditArchRules {
    const val ADMIN_HANDLERS_RECORD_AUDIT = "handlers of an AdminCommand depend on AuditRecorder"

    fun isAdminCommandHandler(): DescribedPredicate<JavaClass> =
        object : DescribedPredicate<JavaClass>("are handlers of an AdminCommand") {
            override fun test(input: JavaClass): Boolean = input.isAssignableTo(CommandHandler::class.java) &&
                !input.isInterface &&
                input.methods.any { method ->
                    method.name == "handle" &&
                        method.rawParameterTypes.firstOrNull()?.isAssignableTo(AdminCommand::class.java) == true
                }
        }

    private fun dependsOnAuditRecorder(): ArchCondition<JavaClass> =
        object : ArchCondition<JavaClass>("depend on AuditRecorder") {
            override fun check(item: JavaClass, events: ConditionEvents) {
                val depends = item.directDependenciesFromSelf.any { it.targetClass.name == AuditRecorder::class.java.name }
                events.add(
                    SimpleConditionEvent(item, depends, "${item.name} handles an AdminCommand but does not depend on AuditRecorder"),
                )
            }
        }

    fun adminCommandHandlersRecordAudit(): ArchRule = classes().that(isAdminCommandHandler())
        .should(dependsOnAuditRecorder())
        .`as`(ADMIN_HANDLERS_RECORD_AUDIT)
}
