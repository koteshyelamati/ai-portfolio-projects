package com.kotesh.orders.consumer;

import com.kotesh.orders.config.OrdersProperties;
import com.kotesh.orders.domain.Order;
import com.kotesh.orders.domain.OrderRepository;
import com.kotesh.orders.domain.OrderNotFoundException;
import com.kotesh.orders.domain.OrderService;
import com.kotesh.orders.domain.OrderStatus;
import com.kotesh.orders.outbox.OrderEvent;
import java.time.Clock;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

/**
 * Simulated payment step for {@code ORDER_PLACED}: captures (confirms) or declines (cancels)
 * the order. The processed-event row, the order change and its outbox event commit together,
 * so a redelivered event finds its row and does nothing.
 */
@Component
public class PaymentHandler {

    public static final String CONSUMER = "payments";
    public static final String DECLINED = "payment declined";

    public enum Outcome { CONFIRMED, DECLINED, DUPLICATE, SKIPPED }

    private static final Logger log = LoggerFactory.getLogger(PaymentHandler.class);

    private final ProcessedEventRepository processed;
    private final OrderRepository orders;
    private final OrderService service;
    private final OrdersProperties properties;
    private final Clock clock;

    public PaymentHandler(ProcessedEventRepository processed, OrderRepository orders, OrderService service,
                          OrdersProperties properties, Clock clock) {
        this.processed = processed;
        this.orders = orders;
        this.service = service;
        this.properties = properties;
        this.clock = clock;
    }

    @Transactional
    public Outcome handle(OrderEvent event) {
        if (processed.existsById(new ProcessedEvent.Key(CONSUMER, event.eventId()))) {
            log.info("Event {} already handled, skipping", event.eventId());
            return Outcome.DUPLICATE;
        }
        processed.saveAndFlush(new ProcessedEvent(CONSUMER, event.eventId(), clock.instant()));

        Order order = orders.findById(event.orderId()).orElseThrow(() -> new OrderNotFoundException(event.orderId()));
        if (order.getStatus() != OrderStatus.PLACED) {
            // e.g. the customer cancelled before payment ran
            log.info("Order {} is {}, no payment taken", order.getId(), order.getStatus());
            return Outcome.SKIPPED;
        }
        if (order.getTotal().compareTo(properties.payments().declineAbove()) > 0) {
            service.cancel(order.getId(), DECLINED);
            return Outcome.DECLINED;
        }
        service.confirm(order.getId());
        return Outcome.CONFIRMED;
    }
}
