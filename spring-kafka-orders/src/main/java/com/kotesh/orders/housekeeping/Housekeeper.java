package com.kotesh.orders.housekeeping;

import com.kotesh.orders.config.OrdersProperties;
import com.kotesh.orders.consumer.ProcessedEventRepository;
import com.kotesh.orders.metrics.OrdersMetrics;
import com.kotesh.orders.outbox.OutboxRepository;
import java.time.Clock;
import java.time.Instant;
import java.util.List;
import java.util.function.Function;
import java.util.function.ToIntFunction;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Pageable;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * Deletes sent outbox rows and processed-event rows once they are older than their retention.
 * Each batch is its own short transaction (select ids, delete those ids), so a large backlog is
 * cleared without one long-running delete holding locks the relay needs. Unsent outbox rows are
 * never deleted, however old.
 */
@Component
public class Housekeeper {

    /** Stops a run that keeps finding rows (e.g. a clock far in the future) from looping forever. */
    static final int MAX_BATCHES_PER_RUN = 1000;

    private static final Logger log = LoggerFactory.getLogger(Housekeeper.class);

    public record Result(int outboxDeleted, int processedEventsDeleted) {
    }

    private final OutboxRepository outbox;
    private final ProcessedEventRepository processed;
    private final OrdersProperties.Housekeeping settings;
    private final TransactionTemplate tx;
    private final OrdersMetrics metrics;
    private final Clock clock;

    public Housekeeper(OutboxRepository outbox, ProcessedEventRepository processed, OrdersProperties properties,
                       TransactionTemplate tx, OrdersMetrics metrics, Clock clock) {
        this.outbox = outbox;
        this.processed = processed;
        this.settings = properties.housekeeping();
        this.tx = tx;
        this.metrics = metrics;
        this.clock = clock;
    }

    public Result run() {
        Instant now = clock.instant();
        int outboxDeleted = deleteInBatches(
                page -> outbox.findSentBefore(now.minus(settings.outboxRetention()), page), outbox::deleteSentByIds);
        int processedDeleted = deleteInBatches(
                page -> processed.findProcessedBefore(now.minus(settings.processedEventsRetention()), page),
                processed::deleteByIds);
        metrics.housekeepingDeleted("outbox", outboxDeleted);
        metrics.housekeepingDeleted("processed_events", processedDeleted);
        if (outboxDeleted > 0 || processedDeleted > 0) {
            log.info("Housekeeping deleted {} outbox rows and {} processed-event rows", outboxDeleted, processedDeleted);
        }
        return new Result(outboxDeleted, processedDeleted);
    }

    private <K> int deleteInBatches(Function<Pageable, List<K>> find, ToIntFunction<List<K>> delete) {
        Pageable page = PageRequest.of(0, settings.batchSize());
        int total = 0;
        for (int i = 0; i < MAX_BATCHES_PER_RUN; i++) {
            Integer deleted = tx.execute(status -> {
                List<K> ids = find.apply(page);
                return ids.isEmpty() ? 0 : delete.applyAsInt(ids);
            });
            int n = deleted == null ? 0 : deleted;
            total += n;
            if (n < settings.batchSize()) {
                break;
            }
        }
        return total;
    }
}
