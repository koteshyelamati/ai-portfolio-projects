package com.kotesh.orders.outbox;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.kotesh.orders.domain.Order;
import java.time.Clock;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

/** Appends an order event to the outbox inside the caller's transaction. */
@Component
public class OutboxWriter {

    private final OutboxRepository outbox;
    private final ObjectMapper json;
    private final Clock clock;

    public OutboxWriter(OutboxRepository outbox, ObjectMapper json, Clock clock) {
        this.outbox = outbox;
        this.json = json;
        this.clock = clock;
    }

    /**
     * @param orderVersion the version the order will have once the transaction commits
     *                     (consumers use it to drop stale snapshots)
     */
    @Transactional(propagation = Propagation.MANDATORY)
    public OutboxEvent append(EventType type, Order order, long orderVersion) {
        OrderEvent event = OrderEvent.of(type, order, orderVersion, clock.instant());
        String payload;
        try {
            payload = json.writeValueAsString(event);
        } catch (JsonProcessingException e) {
            throw new IllegalStateException("could not serialise " + type + " for order " + order.getId(), e);
        }
        return outbox.save(new OutboxEvent(event.eventId(), order.getId(), type, payload, event.occurredAt()));
    }
}
