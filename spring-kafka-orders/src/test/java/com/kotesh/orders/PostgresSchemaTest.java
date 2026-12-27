package com.kotesh.orders;

import static org.assertj.core.api.Assertions.assertThat;

import com.kotesh.orders.domain.Order;
import com.kotesh.orders.domain.OrderService;
import com.kotesh.orders.domain.OrderStatus;
import com.kotesh.orders.domain.PlaceOrderCommand;
import com.kotesh.orders.outbox.OutboxEvent;
import com.kotesh.orders.outbox.OutboxRepository;
import java.math.BigDecimal;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.data.domain.PageRequest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.utility.DockerImageName;

/**
 * The {@code postgres} profile against a real PostgreSQL 16: Flyway schema, JPA mapping and the
 * outbox row locking the relay relies on. Runs in CI; skipped on machines without Docker.
 */
@SpringBootTest(properties = {
    "orders.outbox.relay-enabled=false",
    "orders.housekeeping.enabled=false",
    "orders.payments.consumer-enabled=false",
    "orders.projection.enabled=false",
    "spring.kafka.admin.auto-create=false"
})
@ActiveProfiles("postgres")
@Testcontainers(disabledWithoutDocker = true)
class PostgresSchemaTest {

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
    Flyway flyway;

    @Autowired
    OrderService service;

    @Autowired
    OutboxRepository outbox;

    @Autowired
    JdbcTemplate jdbc;

    @Autowired
    PlatformTransactionManager txManager;

    @Test
    void migratesAndRoundTripsAnOrderWithItsEvents() {
        assertThat(flyway.info().pending()).isEmpty();
        assertThat(jdbc.queryForObject("select version()", String.class)).startsWith("PostgreSQL 16");

        Order order = service.place(new PlaceOrderCommand("cust-pg", "EUR", List.of(
                new PlaceOrderCommand.Line("SKU-1", 3, new BigDecimal("3.33")))), "pg-key").order();
        service.confirm(order.getId());

        Order loaded = service.get(order.getId());
        assertThat(loaded.getStatus()).isEqualTo(OrderStatus.CONFIRMED);
        assertThat(loaded.getTotal()).isEqualByComparingTo("9.99");
        assertThat(loaded.getVersion()).isEqualTo(1);
        assertThat(outbox.findByAggregateIdOrderByIdAsc(order.getId())).hasSize(2);
        assertThat(service.place(new PlaceOrderCommand("cust-pg", "EUR", List.of(
                new PlaceOrderCommand.Line("SKU-1", 3, new BigDecimal("3.33")))), "pg-key").replayed()).isTrue();
    }

    @Test
    void aSecondRelayWaitsForTheFirstAndThenSkipsTheRowsItSent() throws Exception {
        jdbc.update("update outbox set sent_at = now()");
        for (int i = 0; i < 2; i++) {
            jdbc.update("insert into outbox (event_id, aggregate_id, event_type, payload, created_at) values (?, ?, 'ORDER_PLACED', '{}', now())",
                    UUID.randomUUID(), UUID.randomUUID());
        }
        TransactionTemplate tx = new TransactionTemplate(txManager);
        CountDownLatch locked = new CountDownLatch(1);

        CompletableFuture<Integer> first = CompletableFuture.supplyAsync(() -> tx.execute(s -> {
            List<OutboxEvent> batch = outbox.lockUnsent(PageRequest.of(0, 10));
            locked.countDown();
            sleep(700);
            batch.forEach(e -> jdbc.update("update outbox set sent_at = now() where id = ?", e.getId()));
            return batch.size();
        }));
        assertThat(locked.await(10, TimeUnit.SECONDS)).isTrue();

        long start = System.nanoTime();
        List<OutboxEvent> second = tx.execute(s -> outbox.lockUnsent(PageRequest.of(0, 10)));
        long waitedMs = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start);

        assertThat(first.get(10, TimeUnit.SECONDS)).isEqualTo(2);
        assertThat(second).as("rows sent by the first relay are not returned again").isEmpty();
        assertThat(waitedMs).as("blocked on the first relay's locks").isGreaterThanOrEqualTo(400);
    }

    private static void sleep(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException(e);
        }
    }
}
