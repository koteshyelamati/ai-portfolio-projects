package com.kotesh.orders.outbox;

import com.kotesh.orders.domain.Order;
import com.kotesh.orders.domain.OrderLine;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

/**
 * The event contract on {@code orders.events}: a full snapshot of the order after the change,
 * so consumers never need to call back into the order service.
 */
public record OrderEvent(
        UUID eventId,
        EventType type,
        UUID orderId,
        long orderVersion,
        String customerId,
        String status,
        String currency,
        BigDecimal total,
        List<Line> lines,
        String cancelReason,
        Instant occurredAt) {

    public record Line(String sku, int quantity, BigDecimal unitPrice) {
    }

    public static OrderEvent of(EventType type, Order order, long orderVersion, Instant occurredAt) {
        List<Line> lines = order.getLines().stream()
                .map((OrderLine l) -> new Line(l.getSku(), l.getQuantity(), l.getUnitPrice()))
                .toList();
        return new OrderEvent(UUID.randomUUID(), type, order.getId(), orderVersion, order.getCustomerId(),
                order.getStatus().name(), order.getCurrency(), order.getTotal(), lines,
                order.getCancelReason(), occurredAt);
    }
}
