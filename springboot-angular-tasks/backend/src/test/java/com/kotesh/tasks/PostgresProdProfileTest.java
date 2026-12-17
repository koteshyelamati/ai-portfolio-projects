package com.kotesh.tasks;

import static org.assertj.core.api.Assertions.assertThat;

import com.kotesh.tasks.task.TaskPriority;
import com.kotesh.tasks.task.TaskRequest;
import com.kotesh.tasks.task.TaskService;
import com.kotesh.tasks.task.TaskStatus;
import java.time.LocalDate;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.utility.DockerImageName;

/**
 * Boots the {@code prod} profile against a real PostgreSQL. Runs in CI (Docker
 * available) and is skipped on machines without Docker.
 */
@SpringBootTest
@ActiveProfiles("prod")
@Testcontainers(disabledWithoutDocker = true)
class PostgresProdProfileTest {

    /** ECR Public mirror of the official image: avoids Docker Hub pull rate limits in CI. */
    private static final DockerImageName POSTGRES = DockerImageName
            .parse("public.ecr.aws/docker/library/postgres:16-alpine")
            .asCompatibleSubstituteFor("postgres");

    @Container
    static final PostgreSQLContainer<?> postgres = new PostgreSQLContainer<>(POSTGRES);

    @DynamicPropertySource
    static void database(DynamicPropertyRegistry registry) {
        registry.add("DATABASE_URL", postgres::getJdbcUrl);
        registry.add("DATABASE_USERNAME", postgres::getUsername);
        registry.add("DATABASE_PASSWORD", postgres::getPassword);
    }

    @Autowired
    private Flyway flyway;

    @Autowired
    private TaskService service;

    @Autowired
    private JdbcTemplate jdbc;

    @Test
    void migratesPostgresAndRoundTripsATask() {
        assertThat(flyway.info().pending()).isEmpty();
        assertThat(jdbc.queryForObject("SELECT version()", String.class)).startsWith("PostgreSQL 16");

        var created = service.create(new TaskRequest(
                "Deploy to RDS", null, null, TaskPriority.HIGH, LocalDate.of(2026, 12, 31)));
        var moved = service.updateStatus(created.id(), TaskStatus.IN_PROGRESS);

        assertThat(moved.status()).isEqualTo(TaskStatus.IN_PROGRESS);
        assertThat(service.list(TaskStatus.IN_PROGRESS, false))
                .extracting(t -> t.title())
                .containsExactly("Deploy to RDS");
    }
}
