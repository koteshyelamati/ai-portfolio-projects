package com.kotesh.orders.metrics;

import static org.assertj.core.api.Assertions.assertThat;

import com.kotesh.orders.consumer.InvalidEventException;
import com.kotesh.orders.outbox.OutboxRepository;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.time.Clock;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.kafka.listener.ListenerExecutionFailedException;

class OrdersMetricsTest {

    private static final Instant NOW = Instant.parse("2026-12-27T12:00:00Z");

    private final SimpleMeterRegistry registry = new SimpleMeterRegistry();
    private final OrdersMetrics metrics = new OrdersMetrics(registry);
    private final OutboxRepository outbox = Mockito.mock(OutboxRepository.class);
    private final OutboxLagSampler sampler = new OutboxLagSampler(outbox, metrics, Clock.fixed(NOW, ZoneOffset.UTC));

    private double age() {
        return registry.get("orders.outbox.oldest.unsent.age").timeGauge().value(TimeUnit.SECONDS);
    }

    @Test
    void outboxLagIsTheUnsentCountAndTheAgeOfTheOldestRow() {
        Mockito.when(outbox.countBySentAtIsNull()).thenReturn(3L);
        Mockito.when(outbox.findOldestUnsentCreatedAt()).thenReturn(NOW.minusSeconds(90));

        sampler.sample();

        assertThat(registry.get("orders.outbox.unsent").gauge().value()).isEqualTo(3);
        assertThat(age()).isEqualTo(90);
    }

    @Test
    void anEmptyOutboxHasNoLagAndSkipsTheSecondQuery() {
        Mockito.when(outbox.countBySentAtIsNull()).thenReturn(0L);

        sampler.sample();

        assertThat(registry.get("orders.outbox.unsent").gauge().value()).isZero();
        assertThat(age()).isZero();
        Mockito.verify(outbox, Mockito.never()).findOldestUnsentCreatedAt();
    }

    @Test
    void aFailedSampleKeepsTheLastValues() {
        Mockito.when(outbox.countBySentAtIsNull()).thenReturn(2L).thenThrow(new IllegalStateException("db down"));
        Mockito.when(outbox.findOldestUnsentCreatedAt()).thenReturn(NOW.minusSeconds(5));

        sampler.sample();
        sampler.sample();

        assertThat(registry.get("orders.outbox.unsent").gauge().value()).isEqualTo(2);
        assertThat(age()).isEqualTo(5);
    }

    @Test
    void aClockBehindTheRowNeverReportsANegativeAge() {
        metrics.outboxLag(1, -1500);
        assertThat(age()).isZero();
    }

    @Test
    void deadLettersAreTaggedWithTheListenersExceptionNotSpringsWrapper() {
        metrics.deadLettered(new ListenerExecutionFailedException("listener failed", new InvalidEventException("bad")));
        metrics.deadLettered(new IllegalStateException("boom"));

        assertThat(registry.get("orders.dlt.published").tag("exception", "InvalidEventException").counter().count())
                .isEqualTo(1);
        assertThat(registry.get("orders.dlt.published").tag("exception", "IllegalStateException").counter().count())
                .isEqualTo(1);
    }

    @Test
    void zeroDeletedRowsCreateNoMeter() {
        metrics.housekeepingDeleted("outbox", 0);
        assertThat(registry.find("orders.housekeeping.deleted").counter()).isNull();
    }
}
