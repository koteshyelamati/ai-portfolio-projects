package com.kotesh.orders.outbox;

import com.kotesh.orders.config.OrdersProperties;
import com.kotesh.orders.metrics.OrdersMetrics;
import java.nio.charset.StandardCharsets;
import java.time.Clock;
import java.util.List;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.data.domain.PageRequest;
import org.springframework.kafka.core.KafkaOperations;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

/**
 * Sends unsent outbox rows to Kafka in id order. A row is marked sent only after the broker
 * acks it; the batch stops at the first failure, so a later event for the same order can't
 * overtake an earlier one. Delivery is at-least-once (a crash after the ack but before the
 * commit resends the row); consumers de-duplicate on {@code eventId}.
 */
@Component
public class OutboxRelay {

    public static final String HEADER_EVENT_ID = "eventId";
    public static final String HEADER_EVENT_TYPE = "eventType";

    private static final Logger log = LoggerFactory.getLogger(OutboxRelay.class);

    private final OutboxRepository outbox;
    private final KafkaOperations<String, String> kafka;
    private final OrdersProperties properties;
    private final OrdersMetrics metrics;
    private final Clock clock;

    public OutboxRelay(OutboxRepository outbox, KafkaOperations<String, String> kafka,
                       OrdersProperties properties, OrdersMetrics metrics, Clock clock) {
        this.outbox = outbox;
        this.kafka = kafka;
        this.properties = properties;
        this.metrics = metrics;
        this.clock = clock;
    }

    /** @return the number of rows sent in this batch */
    @Transactional
    public int relayBatch() {
        List<OutboxEvent> batch = outbox.lockUnsent(PageRequest.of(0, properties.outbox().batchSize()));
        int sent = 0;
        for (OutboxEvent event : batch) {
            try {
                send(event);
            } catch (Exception e) {
                String error = describe(e);
                event.recordFailure(error);
                metrics.sendFailed(event.getEventType().name());
                log.warn("Outbox event {} ({} for order {}) not sent, attempt {}: {}", event.getId(),
                        event.getEventType(), event.getAggregateId(), event.getAttempts(), event.getLastError());
                if (e instanceof InterruptedException) {
                    Thread.currentThread().interrupt();
                }
                break;
            }
            event.markSent(clock.instant());
            metrics.eventSent(event.getEventType().name());
            sent++;
        }
        return sent;
    }

    private void send(OutboxEvent event) throws InterruptedException, ExecutionException, TimeoutException {
        ProducerRecord<String, String> record = new ProducerRecord<>(
                properties.topic(), event.getAggregateId().toString(), event.getPayload());
        record.headers().add(HEADER_EVENT_ID, event.getEventId().toString().getBytes(StandardCharsets.UTF_8));
        record.headers().add(HEADER_EVENT_TYPE, event.getEventType().name().getBytes(StandardCharsets.UTF_8));
        kafka.send(record).get(properties.outbox().sendTimeout().toMillis(), TimeUnit.MILLISECONDS);
    }

    private static String describe(Throwable e) {
        Throwable cause = e instanceof ExecutionException && e.getCause() != null ? e.getCause() : e;
        return cause.getClass().getSimpleName() + (cause.getMessage() == null ? "" : ": " + cause.getMessage());
    }
}
