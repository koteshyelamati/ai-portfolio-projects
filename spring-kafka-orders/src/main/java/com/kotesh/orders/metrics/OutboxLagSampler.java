package com.kotesh.orders.metrics;

import com.kotesh.orders.outbox.OutboxRepository;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

/**
 * Samples outbox lag on a schedule, so a Prometheus scrape never runs a query. Both values
 * come from {@code outbox_unsent_idx}.
 */
@Component
public class OutboxLagSampler {

    private static final Logger log = LoggerFactory.getLogger(OutboxLagSampler.class);

    private final OutboxRepository outbox;
    private final OrdersMetrics metrics;
    private final Clock clock;

    public OutboxLagSampler(OutboxRepository outbox, OrdersMetrics metrics, Clock clock) {
        this.outbox = outbox;
        this.metrics = metrics;
        this.clock = clock;
    }

    @Scheduled(fixedDelayString = "${orders.metrics.outbox-sample-interval:10s}")
    @Transactional(readOnly = true)
    public void sample() {
        try {
            long unsent = outbox.countBySentAtIsNull();
            Instant oldest = unsent == 0 ? null : outbox.findOldestUnsentCreatedAt();
            long age = oldest == null ? 0 : Duration.between(oldest, clock.instant()).toMillis();
            metrics.outboxLag(unsent, age);
        } catch (RuntimeException e) {
            // keep the last sample; the next run tries again
            log.warn("Outbox lag sample failed: {}", e.toString());
        }
    }
}
