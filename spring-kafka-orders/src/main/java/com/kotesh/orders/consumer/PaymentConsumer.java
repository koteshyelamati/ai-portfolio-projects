package com.kotesh.orders.consumer;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.kotesh.orders.metrics.OrdersMetrics;
import com.kotesh.orders.outbox.EventType;
import com.kotesh.orders.outbox.OrderEvent;
import com.kotesh.orders.outbox.OutboxRelay;
import java.nio.charset.StandardCharsets;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.common.header.Header;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;

@Component
@ConditionalOnProperty(prefix = "orders.payments", name = "consumer-enabled", havingValue = "true", matchIfMissing = true)
public class PaymentConsumer {

    private static final Logger log = LoggerFactory.getLogger(PaymentConsumer.class);

    private final ObjectMapper json;
    private final PaymentHandler handler;
    private final OrdersMetrics metrics;

    public PaymentConsumer(ObjectMapper json, PaymentHandler handler, OrdersMetrics metrics) {
        this.json = json;
        this.handler = handler;
        this.metrics = metrics;
    }

    @KafkaListener(id = "payments", topics = "${orders.topic}", groupId = "orders-payments")
    public void onEvent(ConsumerRecord<String, String> record) {
        OrderEvent event = parse(record);
        if (event.type() != EventType.ORDER_PLACED) {
            return;
        }
        PaymentHandler.Outcome outcome = handler.handle(event);
        metrics.paymentOutcome(outcome.name());
        log.info("Payment for order {} (event {}): {}", event.orderId(), event.eventId(), outcome);
    }

    OrderEvent parse(ConsumerRecord<String, String> record) {
        if (record.value() == null) {
            throw new InvalidEventException("empty record at offset " + record.offset());
        }
        OrderEvent event;
        try {
            event = json.readValue(record.value(), OrderEvent.class);
        } catch (JsonProcessingException e) {
            throw new InvalidEventException("unreadable event at offset " + record.offset() + ": " + e.getOriginalMessage(), e);
        }
        if (event.eventId() == null || event.type() == null || event.orderId() == null) {
            throw new InvalidEventException("event at offset " + record.offset() + " lacks eventId, type or orderId");
        }
        Header header = record.headers().lastHeader(OutboxRelay.HEADER_EVENT_ID);
        if (header != null && !new String(header.value(), StandardCharsets.UTF_8).equals(event.eventId().toString())) {
            throw new InvalidEventException("eventId header does not match the payload at offset " + record.offset());
        }
        return event;
    }
}
