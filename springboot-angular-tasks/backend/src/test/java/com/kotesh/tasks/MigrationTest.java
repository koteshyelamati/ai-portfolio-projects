package com.kotesh.tasks;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import org.flywaydb.core.Flyway;
import org.flywaydb.core.api.MigrationState;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.annotation.Transactional;

/**
 * The context only starts if Hibernate's schema validation accepts the migrated
 * schema, so loading it is the entity/migration drift check.
 */
@SpringBootTest
@Transactional // roll back rows inserted here; the in-memory DB is shared across test contexts
class MigrationTest {

    @Autowired
    private Flyway flyway;

    @Autowired
    private JdbcTemplate jdbc;

    @Test
    void allMigrationsAreApplied() {
        var migrations = flyway.info().all();
        assertThat(migrations).isNotEmpty();
        assertThat(migrations).allSatisfy(m -> assertThat(m.getState()).isEqualTo(MigrationState.SUCCESS));
        assertThat(flyway.info().pending()).isEmpty();
    }

    @Test
    void databaseRejectsUnknownStatusValues() {
        assertThatThrownBy(() -> jdbc.update("""
                INSERT INTO tasks (title, status, priority, created_at, updated_at)
                VALUES ('bad', 'BLOCKED', 'LOW', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                """))
                .satisfies(e -> assertThat(e.getMessage()).containsIgnoringCase("tasks_status_check"));
    }

    @Test
    void versionDefaultsToZeroForRowsInsertedOutsideJpa() {
        jdbc.update("""
                INSERT INTO tasks (title, status, priority, created_at, updated_at)
                VALUES ('imported', 'TODO', 'LOW', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                """);
        assertThat(jdbc.queryForObject("SELECT version FROM tasks WHERE title = 'imported'", Long.class))
                .isZero();
    }
}
