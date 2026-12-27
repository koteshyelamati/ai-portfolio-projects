package com.kotesh.orders.outbox;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.kotesh.orders.config.OrdersProperties;
import com.kotesh.orders.metrics.OrdersMetrics;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.errors.TimeoutException;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.data.domain.Pageable;
import org.springframework.kafka.core.KafkaOperations;
import org.springframework.kafka.support.SendResult;

class OutboxRelayTest {

    private static final Instant NOW = Instant.parse("2026-12-26T12:00:00Z");

    private final OutboxRepository repository = mock(OutboxRepository.class);
    @SuppressWarnings("unchecked")
    private final KafkaOperations<String, String> kafka = mock(KafkaOperations.class);
    private final OrdersProperties properties = new OrdersProperties("orders.events", 3,
            new OrdersProperties.Outbox(true, 10, Duration.ofSeconds(1), Duration.ofMillis(500)),
            new OrdersProperties.Payments(true, new BigDecimal("100"), 3, Duration.ofSeconds(1)), null, null);
    private final SimpleMeterRegistry registry = new SimpleMeterRegistry();
    private final OutboxRelay relay = new OutboxRelay(repository, kafka, properties, new OrdersMetrics(registry),
            Clock.fixed(NOW, ZoneOffset.UTC));

    private double count(String name, String type) {
        var counter = registry.find(name).tag("type", type).counter();
        return counter == null ? 0 : counter.count();
    }

    private static OutboxEvent event(UUID order, EventType type) {
        return new OutboxEvent(UUID.randomUUID(), order, type, "{\"type\":\"" + type + "\"}", NOW.minusSeconds(5));
    }

    private static CompletableFuture<SendResult<String, String>> ok() {
        return CompletableFuture.completedFuture(null);
    }

    @Test
    void sendsEveryRowWithKeyAndHeadersAndMarksItSent() {
        UUID order = UUID.randomUUID();
        OutboxEvent placed = event(order, EventType.ORDER_PLACED);
        OutboxEvent confirmed = event(order, EventType.ORDER_CONFIRMED);
        when(repository.lockUnsent(any(Pageable.class))).thenReturn(List.of(placed, confirmed));
        when(kafka.send(any(ProducerRecord.class))).thenReturn(ok());

        assertThat(relay.relayBatch()).isEqualTo(2);

        @SuppressWarnings("unchecked")
        ArgumentCaptor<ProducerRecord<String, String>> sent = ArgumentCaptor.forClass(ProducerRecord.class);
        verify(kafka, times(2)).send(sent.capture());
        ProducerRecord<String, String> first = sent.getAllValues().get(0);
        assertThat(first.topic()).isEqualTo("orders.events");
        assertThat(first.key()).isEqualTo(order.toString());
        assertThat(first.value()).isEqualTo(placed.getPayload());
        assertThat(new String(first.headers().lastHeader(OutboxRelay.HEADER_EVENT_ID).value(), StandardCharsets.UTF_8))
                .isEqualTo(placed.getEventId().toString());
        assertThat(new String(first.headers().lastHeader(OutboxRelay.HEADER_EVENT_TYPE).value(), StandardCharsets.UTF_8))
                .isEqualTo("ORDER_PLACED");
        assertThat(sent.getAllValues().get(1).value()).isEqualTo(confirmed.getPayload());

        assertThat(placed.getSentAt()).isEqualTo(NOW);
        assertThat(placed.getAttempts()).isEqualTo(1);
        assertThat(confirmed.getSentAt()).isEqualTo(NOW);
        assertThat(count("orders.outbox.sent", "ORDER_PLACED")).isEqualTo(1);
        assertThat(count("orders.outbox.sent", "ORDER_CONFIRMED")).isEqualTo(1);
        assertThat(count("orders.outbox.send.failures", "ORDER_PLACED")).isZero();
    }

    @Test
    void stopsAtTheFirstFailureSoLaterEventsCannotOvertakeIt() {
        OutboxEvent a = event(UUID.randomUUID(), EventType.ORDER_PLACED);
        OutboxEvent b = event(UUID.randomUUID(), EventType.ORDER_PLACED);
        OutboxEvent c = event(UUID.randomUUID(), EventType.ORDER_PLACED);
        when(repository.lockUnsent(any(Pageable.class))).thenReturn(List.of(a, b, c));
        when(kafka.send(any(ProducerRecord.class)))
                .thenReturn(ok())
                .thenReturn(CompletableFuture.failedFuture(new TimeoutException("Topic orders.events not present in metadata")));

        assertThat(relay.relayBatch()).isEqualTo(1);

        verify(kafka, times(2)).send(any(ProducerRecord.class));
        assertThat(a.getSentAt()).isNotNull();
        assertThat(b.getSentAt()).isNull();
        assertThat(b.getAttempts()).isEqualTo(1);
        assertThat(b.getLastError()).isEqualTo("TimeoutException: Topic orders.events not present in metadata");
        assertThat(c.getAttempts()).isZero();
        assertThat(c.getLastError()).isNull();
        assertThat(count("orders.outbox.sent", "ORDER_PLACED")).isEqualTo(1);
        assertThat(count("orders.outbox.send.failures", "ORDER_PLACED")).isEqualTo(1);
    }

    @Test
    void aSendThatThrowsImmediatelyIsRecordedAndTheErrorIsTruncated() {
        OutboxEvent a = event(UUID.randomUUID(), EventType.ORDER_CANCELLED);
        when(repository.lockUnsent(any(Pageable.class))).thenReturn(List.of(a));
        when(kafka.send(any(ProducerRecord.class))).thenThrow(new IllegalStateException("x".repeat(5000)));

        assertThat(relay.relayBatch()).isZero();
        assertThat(a.getLastError()).hasSize(OutboxEvent.MAX_ERROR_LENGTH).startsWith("IllegalStateException: xxx");

        // Next run succeeds: error cleared, attempts counted.
        when(kafka.send(any(ProducerRecord.class))).thenReturn(ok());
        assertThat(relay.relayBatch()).isEqualTo(1);
        assertThat(a.getAttempts()).isEqualTo(2);
        assertThat(a.getLastError()).isNull();
    }

    @Test
    void readsAtMostOneBatch() {
        when(repository.lockUnsent(any(Pageable.class))).thenReturn(List.of());
        assertThat(relay.relayBatch()).isZero();
        ArgumentCaptor<Pageable> page = ArgumentCaptor.forClass(Pageable.class);
        verify(repository).lockUnsent(page.capture());
        assertThat(page.getValue().getPageSize()).isEqualTo(10);
    }
}
