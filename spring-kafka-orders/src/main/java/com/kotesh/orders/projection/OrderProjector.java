package com.kotesh.orders.projection;

import com.kotesh.orders.metrics.OrdersMetrics;
import com.kotesh.orders.outbox.OrderEvent;
import java.time.Clock;
import java.util.Optional;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

/**
 * Applies an order snapshot to the read model if it is newer than the stored one. Events for
 * one order share a partition, so they normally arrive in order; this check covers what
 * at-least-once delivery and DLT replays add: redeliveries, and old snapshots arriving late.
 */
@Component
public class OrderProjector {

    /** {@code APPLIED}: stored; {@code STALE}: an older or equal version was dropped. */
    public enum Result { APPLIED, STALE }

    private static final Logger log = LoggerFactory.getLogger(OrderProjector.class);

    private final OrderSummaryRepository summaries;
    private final OrdersMetrics metrics;
    private final Clock clock;

    public OrderProjector(OrderSummaryRepository summaries, OrdersMetrics metrics, Clock clock) {
        this.summaries = summaries;
        this.metrics = metrics;
        this.clock = clock;
    }

    @Transactional
    public Result apply(OrderEvent event) {
        Optional<OrderSummary> stored = summaries.lockById(event.orderId());
        Result result;
        if (stored.isEmpty()) {
            summaries.saveAndFlush(OrderSummary.from(event, clock.instant()));
            result = Result.APPLIED;
        } else if (event.orderVersion() > stored.get().getOrderVersion()) {
            stored.get().apply(event, clock.instant());
            result = Result.APPLIED;
        } else {
            log.debug("Dropped snapshot v{} of order {} (have v{})", event.orderVersion(), event.orderId(),
                    stored.get().getOrderVersion());
            result = Result.STALE;
        }
        metrics.projectionSnapshot(result.name());
        return result;
    }
}
