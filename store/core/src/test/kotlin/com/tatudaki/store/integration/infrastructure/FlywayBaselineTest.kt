package com.tatudaki.store.integration.infrastructure

import com.tatudaki.store.support.PostgresIntegrationTest
import io.kotest.matchers.shouldBe
import java.sql.DriverManager
import java.sql.ResultSet
import org.flywaydb.core.Flyway
import org.junit.jupiter.api.Test

class FlywayBaselineTest : PostgresIntegrationTest() {
    private fun flyway() = Flyway.configure()
        .dataSource(postgres.jdbcUrl, postgres.username, postgres.password)
        .baselineOnMigrate(false)
        .load()

    private fun <T> query(sql: String, read: (ResultSet) -> T): T =
        DriverManager.getConnection(postgres.jdbcUrl, postgres.username, postgres.password).use { connection ->
            connection.createStatement().use { statement ->
                statement.executeQuery(sql).use { rows ->
                    rows.next()
                    read(rows)
                }
            }
        }

    @Test
    fun `applies V1 once on an empty database and a second run applies nothing`() {
        val first = flyway().migrate()
        first.success shouldBe true
        first.migrationsExecuted shouldBe 1

        query("select count(*) from flyway_schema_history where success") { it.getInt(1) } shouldBe 1
        query("select version from flyway_schema_history where success") { it.getString(1) } shouldBe "1"
        query("select count(*) from baseline_marker") { it.getInt(1) } shouldBe 1
        query("select id from baseline_marker") { it.getInt(1) } shouldBe 1

        val second = flyway().migrate()
        second.success shouldBe true
        second.migrationsExecuted shouldBe 0
        query("select count(*) from flyway_schema_history") { it.getInt(1) } shouldBe 1
    }
}
