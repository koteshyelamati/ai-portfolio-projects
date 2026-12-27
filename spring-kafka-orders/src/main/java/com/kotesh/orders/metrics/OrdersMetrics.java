package com.kotesh.orders.metrics;

import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.TimeGauge;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;
import org.springframework.stereotype.Component;

/**
 * The service's own meters, all prefixed {@code orders.} (Prometheus: {@code orders_...}).
 * Tag values come from enums or exception class names, so cardinality stays bounded.
 */
@Component
public class OrdersMetrics {

    private final MeterRegistry registry;
    private final AtomicLong unsent = new AtomicLong();
    private final AtomicLong oldestUnsentAgeMillis = new AtomicLong();

    public OrdersMetrics(MeterRegistry registry) {
        this.registry = registry;
        registry.gauge("orders.outbox.unsent", unsent);
        TimeGauge.builder("orders.outbox.oldest.unsent.age", oldestUnsentAgeMillis, TimeUnit.MILLISECONDS, AtomicLong::get)
                .description("Age of the oldest outbox row not yet sent (0 when none); sampled, not per scrape")
                .register(registry);
    }

    public void eventSent(String eventType) {
        counter("orders.outbox.sent", "type", eventType).increment();
    }

    public void sendFailed(String eventType) {
        counter("orders.outbox.send.failures", "type", eventType).increment();
    }

    /** Last sampled outbox lag. */
    public void outboxLag(long unsentRows, long oldestAgeMillis) {
        unsent.set(unsentRows);
        oldestUnsentAgeMillis.set(Math.max(0, oldestAgeMillis));
    }

    public void paymentOutcome(String outcome) {
        counter("orders.payments", "outcome", outcome).increment();
    }

    public void deadLettered(Throwable cause) {
        counter("orders.dlt.published", "exception", rootCause(cause).getSimpleName()).increment();
    }

    public void dltReplayed() {
        registry.counter("orders.dlt.replayed").increment();
    }

    public void housekeepingDeleted(String table, int rows) {
        if (rows > 0) {
            counter("orders.housekeeping.deleted", "table", table).increment(rows);
        }
    }

    public void projectionSnapshot(String result) {
        counter("orders.projection.snapshots", "result", result).increment();
    }

    private Counter counter(String name, String tag, String value) {
        return registry.counter(name, tag, value);
    }

    /** The listener's own exception, not Spring's ListenerExecutionFailedException wrapper. */
    static Class<?> rootCause(Throwable e) {
        Throwable t = e;
        while (t.getCause() != null && t.getCause() != t
                && t.getClass().getName().startsWith("org.springframework.kafka.")) {
            t = t.getCause();
        }
        return t.getClass();
    }
}
