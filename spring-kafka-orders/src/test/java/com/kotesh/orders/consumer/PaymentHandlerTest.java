package com.kotesh.orders.consumer;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.kotesh.orders.domain.Order;
import com.kotesh.orders.domain.OrderNotFoundException;
import com.kotesh.orders.domain.OrderService;
import com.kotesh.orders.domain.OrderStatus;
import com.kotesh.orders.domain.PlaceOrderCommand;
import com.kotesh.orders.outbox.EventType;
import com.kotesh.orders.outbox.OrderEvent;
import com.kotesh.orders.outbox.OutboxEvent;
import com.kotesh.orders.outbox.OutboxRepository;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

/** The payment step without Kafka: events are read back from the outbox and handed over directly. */
@SpringBootTest(properties = {
    "orders.outbox.relay-enabled=false",
    "orders.payments.consumer-enabled=false",
    "orders.projection.enabled=false",
    "orders.payments.decline-above=100.00",
    "spring.kafka.admin.auto-create=false"
})
class PaymentHandlerTest {

    @Autowired
    PaymentHandler handler;

    @Autowired
    OrderService service;

    @Autowired
    OutboxRepository outbox;

    @Autowired
    ProcessedEventRepository processed;

    @Autowired
    ObjectMapper json;

    private Order place(String unitPrice) {
        return service.place(new PlaceOrderCommand("cust-1", "EUR",
                List.of(new PlaceOrderCommand.Line("SKU-1", 1, new BigDecimal(unitPrice)))), null).order();
    }

    private List<OutboxEvent> events(Order order) {
        return outbox.findByAggregateIdOrderByIdAsc(order.getId());
    }

    private OrderEvent placedEvent(Order order) throws Exception {
        return json.readValue(events(order).get(0).getPayload(), OrderEvent.class);
    }

    @Test
    void confirmsAnOrderWithinTheLimitAndWritesOrderConfirmed() throws Exception {
        Order order = place("100.00");
        assertThat(handler.handle(placedEvent(order))).isEqualTo(PaymentHandler.Outcome.CONFIRMED);

        Order after = service.get(order.getId());
        assertThat(after.getStatus()).isEqualTo(OrderStatus.CONFIRMED);
        assertThat(events(order)).extracting(OutboxEvent::getEventType)
                .containsExactly(EventType.ORDER_PLACED, EventType.ORDER_CONFIRMED);
        OrderEvent confirmed = json.readValue(events(order).get(1).getPayload(), OrderEvent.class);
        assertThat(confirmed.orderVersion()).isEqualTo(1);
        assertThat(confirmed.status()).isEqualTo("CONFIRMED");
    }

    @Test
    void aRedeliveredEventDoesNothing() throws Exception {
        Order order = place("10.00");
        OrderEvent event = placedEvent(order);
        assertThat(handler.handle(event)).isEqualTo(PaymentHandler.Outcome.CONFIRMED);
        assertThat(handler.handle(event)).isEqualTo(PaymentHandler.Outcome.DUPLICATE);

        assertThat(service.get(order.getId()).getVersion()).isEqualTo(1);
        assertThat(events(order)).hasSize(2);
        assertThat(processed.existsById(new ProcessedEvent.Key(PaymentHandler.CONSUMER, event.eventId()))).isTrue();
    }

    @Test
    void declinesAnOrderAboveTheLimit() throws Exception {
        Order order = place("100.01");
        assertThat(handler.handle(placedEvent(order))).isEqualTo(PaymentHandler.Outcome.DECLINED);

        Order after = service.get(order.getId());
        assertThat(after.getStatus()).isEqualTo(OrderStatus.CANCELLED);
        assertThat(after.getCancelReason()).isEqualTo(PaymentHandler.DECLINED);
        assertThat(events(order)).extracting(OutboxEvent::getEventType)
                .containsExactly(EventType.ORDER_PLACED, EventType.ORDER_CANCELLED);
    }

    @Test
    void skipsAnOrderCancelledBeforePaymentRan() throws Exception {
        Order order = place("10.00");
        OrderEvent event = placedEvent(order);
        service.cancel(order.getId(), "changed my mind");

        assertThat(handler.handle(event)).isEqualTo(PaymentHandler.Outcome.SKIPPED);
        assertThat(service.get(order.getId()).getCancelReason()).isEqualTo("changed my mind");
        assertThat(events(order)).hasSize(2);
    }

    @Test
    void aMissingOrderFailsAndLeavesNoProcessedRow() {
        UUID eventId = UUID.randomUUID();
        OrderEvent orphan = new OrderEvent(eventId, EventType.ORDER_PLACED, UUID.randomUUID(), 0, "c", "PLACED",
                "EUR", BigDecimal.ONE, List.of(), null, Instant.now());
        assertThatThrownBy(() -> handler.handle(orphan)).isInstanceOf(OrderNotFoundException.class);
        assertThat(processed.existsById(new ProcessedEvent.Key(PaymentHandler.CONSUMER, eventId)))
                .as("rolled back with the failed attempt").isFalse();
    }
}
