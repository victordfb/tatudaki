package com.tatudaki.store.admin.infrastructure

import arrow.core.Either
import com.tatudaki.store.auditfixtures.RenameThing
import com.tatudaki.store.auditfixtures.RenameThingHandler
import com.tatudaki.store.support.CoreTestApplication
import com.tatudaki.store.support.PostgresIntegrationTest
import com.tatudaki.store.support.runSuspend
import com.trendyol.kediatr.Mediator
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.context.annotation.Import
import org.springframework.jdbc.core.JdbcTemplate

@SpringBootTest(
    classes = [CoreTestApplication::class],
    properties = ["spring.jpa.open-in-view=false", "spring.flyway.enabled=true", "qa.context=admin-atomicity"],
)
@Import(RenameThingHandler::class)
class AdminAuditAtomicityTest : PostgresIntegrationTest() {
    @Autowired lateinit var mediator: Mediator

    @Autowired lateinit var jdbc: JdbcTemplate

    @BeforeEach
    fun prepare() {
        jdbc.execute("create table if not exists qa_thing (id text primary key, name text not null)")
        jdbc.execute("truncate qa_thing")
        jdbc.update("insert into qa_thing (id, name) values ('t1', 'old')")
        jdbc.execute("alter table audit_event disable trigger audit_event_no_truncate")
        jdbc.execute("truncate audit_event restart identity")
        jdbc.execute("alter table audit_event enable trigger audit_event_no_truncate")
    }

    private fun name() = jdbc.queryForObject("select name from qa_thing where id = 't1'", String::class.java)

    private fun auditCount() = jdbc.queryForObject("select count(*) from audit_event", Int::class.java)

    @Test
    fun `an audited admin command writes the change and one complete audit row`() {
        runSuspend { mediator.send(RenameThing("t1", "new")) } shouldBe Either.Right(Unit)
        name() shouldBe "new"
        auditCount() shouldBe 1
        val row = jdbc.queryForMap("select actor, action, subject_type, subject_id, outcome, before_state::text b, after_state::text a, reason from audit_event")
        row["actor"] shouldBe "admin"
        row["action"] shouldBe "catalog.rename"
        row["subject_type"] shouldBe "thing"
        row["subject_id"] shouldBe "t1"
        row["outcome"] shouldBe "SUCCESS"
        (row["b"] as String) shouldContain "old"
        (row["a"] as String) shouldContain "new"
        row["reason"] shouldBe "typo"
    }

    @Test
    fun `a failure after the audit call rolls back both the change and the audit row`() {
        val failure = shouldThrow<Throwable> { runSuspend { mediator.send(RenameThing("t1", "new", failAfterAudit = true)) } }
        generateSequence(failure) { it.cause }.any { it is IllegalStateException && it.message == "boom after audit" } shouldBe true
        name() shouldBe "old"
        auditCount() shouldBe 0
    }

    @Test
    fun `the actor comes from the command`() {
        runSuspend { mediator.send(RenameThing("t1", "x", actor = "other-admin", reason = null)) }
        jdbc.queryForObject("select actor from audit_event", String::class.java) shouldBe "other-admin"
        jdbc.queryForObject("select reason from audit_event", String::class.java) shouldBe null
    }
}
