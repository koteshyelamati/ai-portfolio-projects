package com.kotesh.orders.outbox;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/** Polls the outbox; drains full batches back to back so a backlog clears quickly. */
@Component
@ConditionalOnProperty(prefix = "orders.outbox", name = "relay-enabled", havingValue = "true", matchIfMissing = true)
public class OutboxScheduler {

    private static final Logger log = LoggerFactory.getLogger(OutboxScheduler.class);
    private static final int MAX_BATCHES_PER_RUN = 50;

    private final OutboxRelay relay;
    private final int batchSize;

    public OutboxScheduler(OutboxRelay relay, com.kotesh.orders.config.OrdersProperties properties) {
        this.relay = relay;
        this.batchSize = properties.outbox().batchSize();
    }

    @Scheduled(fixedDelayString = "${orders.outbox.poll-interval:500ms}")
    public void poll() {
        try {
            for (int i = 0; i < MAX_BATCHES_PER_RUN; i++) {
                if (relay.relayBatch() < batchSize) {
                    return;
                }
            }
        } catch (RuntimeException e) {
            // e.g. the database is down; the next poll tries again
            log.warn("Outbox relay run failed: {}", e.toString());
        }
    }
}
