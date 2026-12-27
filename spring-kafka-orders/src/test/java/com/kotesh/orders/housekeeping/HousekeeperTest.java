package com.kotesh.orders.housekeeping;

import static org.assertj.core.api.Assertions.assertThat;

import com.kotesh.orders.config.OrdersProperties;
import com.kotesh.orders.consumer.ProcessedEventRepository;
import com.kotesh.orders.metrics.OrdersMetrics;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import com.kotesh.orders.outbox.OutboxRepository;
import java.sql.Timestamp;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.orm.jpa.DataJpaTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

/** Runs the deletes against the Flyway schema on H2. */
@DataJpaTest
class HousekeeperTest {

    private static final Instant NOW = Instant.parse("2026-12-27T12:00:00Z");

    @Autowired
    OutboxRepository outbox;

    @Autowired
    ProcessedEventRepository processed;

    @Autowired
    JdbcTemplate jdbc;

    @Autowired
    PlatformTransactionManager txManager;

    private final SimpleMeterRegistry registry = new SimpleMeterRegistry();

    private Housekeeper housekeeper(int batchSize) {
        var settings = new OrdersProperties.Housekeeping(true, Duration.ofHours(1), batchSize,
                Duration.ofDays(7), Duration.ofDays(30));
        var properties = new OrdersProperties("orders.events", 3, null, null, settings, null);
        return new Housekeeper(outbox, processed, properties, new TransactionTemplate(txManager),
                new OrdersMetrics(registry), Clock.fixed(NOW, ZoneOffset.UTC));
    }

    @BeforeEach
    void empty() {
        jdbc.update("delete from outbox");
        jdbc.update("delete from processed_events");
    }

    private long outboxRow(Instant createdAt, Instant sentAt) {
        jdbc.update("insert into outbox (event_id, aggregate_id, event_type, payload, created_at, sent_at, attempts)"
                        + " values (?, ?, 'ORDER_PLACED', '{}', ?, ?, ?)",
                UUID.randomUUID(), UUID.randomUUID(), Timestamp.from(createdAt),
                sentAt == null ? null : Timestamp.from(sentAt), sentAt == null ? 0 : 1);
        return jdbc.queryForObject("select max(id) from outbox", Long.class);
    }

    private void processedRow(String consumer, Instant at) {
        jdbc.update("insert into processed_events (consumer, event_id, processed_at) values (?, ?, ?)",
                consumer, UUID.randomUUID(), Timestamp.from(at));
    }

    private List<Long> outboxIds() {
        return jdbc.queryForList("select id from outbox order by id", Long.class);
    }

    @Test
    void deletesOnlySentRowsOlderThanTheRetention() {
        Instant cutoff = NOW.minus(Duration.ofDays(7));
        outboxRow(cutoff.minusSeconds(3600), cutoff.minusSeconds(1));                 // sent just before: deleted
        long atCutoff = outboxRow(cutoff.minusSeconds(3600), cutoff);                 // sent exactly at: kept
        long recent = outboxRow(NOW.minusSeconds(60), NOW.minusSeconds(30));          // recent: kept
        long stuck = outboxRow(NOW.minus(Duration.ofDays(60)), null);                 // never sent: kept

        Housekeeper.Result result = housekeeper(100).run();

        assertThat(result.outboxDeleted()).isEqualTo(1);
        assertThat(outboxIds()).containsExactly(atCutoff, recent, stuck);
    }

    @Test
    void deletesABacklogInSeveralBatches() {
        Instant old = NOW.minus(Duration.ofDays(10));
        for (int i = 0; i < 7; i++) {
            outboxRow(old, old.plusSeconds(i));
        }
        long unsent = outboxRow(old, null);

        Housekeeper.Result result = housekeeper(3).run();

        assertThat(result.outboxDeleted()).isEqualTo(7);
        assertThat(outboxIds()).containsExactly(unsent);
        assertThat(registry.get("orders.housekeeping.deleted").tag("table", "outbox").counter().count()).isEqualTo(7);
    }

    @Test
    void deletesProcessedEventsAfterTheirOwnLongerRetention() {
        processedRow("payments", NOW.minus(Duration.ofDays(31)));
        processedRow("projection", NOW.minus(Duration.ofDays(45)));
        processedRow("payments", NOW.minus(Duration.ofDays(29)));   // inside 30 days: kept
        processedRow("payments", NOW.minus(Duration.ofDays(8)));    // older than the outbox retention, still kept

        Housekeeper.Result result = housekeeper(1).run();

        assertThat(result.processedEventsDeleted()).isEqualTo(2);
        assertThat(processed.count()).isEqualTo(2);
    }

    @Test
    void anEmptyDatabaseIsANoOp() {
        assertThat(housekeeper(10).run()).isEqualTo(new Housekeeper.Result(0, 0));
    }
}
