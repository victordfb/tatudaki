package com.tatudaki.store.integration.infrastructure

import com.tatudaki.store.support.PostgresIntegrationTest
import io.kotest.matchers.shouldBe
import java.sql.DriverManager
import java.sql.ResultSet
import org.flywaydb.core.Flyway
import org.junit.jupiter.api.Test
import org.springframework.core.io.support.PathMatchingResourcePatternResolver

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

    private fun migrationFileCount(): Int = PathMatchingResourcePatternResolver()
        .getResources("classpath:db/migration/V*.sql").size

    @Test
    fun `applies every migration once on an empty database and a second run applies nothing`() {
        val expected = migrationFileCount()
        val first = flyway().migrate()
        first.success shouldBe true
        first.migrationsExecuted shouldBe expected

        query("select count(*) from flyway_schema_history where success") { it.getInt(1) } shouldBe expected
        val versions = mutableListOf<String>()
        query("select string_agg(version, ',' order by installed_rank) from flyway_schema_history where success") {
            versions += it.getString(1).split(",")
        }
        versions shouldBe (1..expected).map { it.toString() }
        query("select count(*) from baseline_marker") { it.getInt(1) } shouldBe 1
        query("select id from baseline_marker") { it.getInt(1) } shouldBe 1
        query("select count(*) from integration_event") { it.getInt(1) } shouldBe 0
        query("select count(*) from processed_inbound_message") { it.getInt(1) } shouldBe 0

        val second = flyway().migrate()
        second.success shouldBe true
        second.migrationsExecuted shouldBe 0
        query("select count(*) from flyway_schema_history") { it.getInt(1) } shouldBe expected
    }
}
