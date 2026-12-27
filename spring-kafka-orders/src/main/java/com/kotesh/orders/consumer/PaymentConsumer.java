package com.kotesh.orders.consumer;

import com.kotesh.orders.metrics.OrdersMetrics;
import com.kotesh.orders.outbox.EventType;
import com.kotesh.orders.outbox.OrderEvent;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;

@Component
@ConditionalOnProperty(prefix = "orders.payments", name = "consumer-enabled", havingValue = "true", matchIfMissing = true)
public class PaymentConsumer {

    private static final Logger log = LoggerFactory.getLogger(PaymentConsumer.class);

    private final OrderEventParser parser;
    private final PaymentHandler handler;
    private final OrdersMetrics metrics;

    public PaymentConsumer(OrderEventParser parser, PaymentHandler handler, OrdersMetrics metrics) {
        this.parser = parser;
        this.handler = handler;
        this.metrics = metrics;
    }

    @KafkaListener(id = "payments", topics = "${orders.topic}", groupId = "orders-payments")
    public void onEvent(ConsumerRecord<String, String> record) {
        OrderEvent event = parser.parse(record);
        if (event.type() != EventType.ORDER_PLACED) {
            return;
        }
        PaymentHandler.Outcome outcome = handler.handle(event);
        metrics.paymentOutcome(outcome.name());
        log.info("Payment for order {} (event {}): {}", event.orderId(), event.eventId(), outcome);
    }
}
