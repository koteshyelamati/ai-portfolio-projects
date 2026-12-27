package com.kotesh.orders.projection;

import com.kotesh.orders.consumer.OrderEventParser;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;

/** Its own consumer group: reads every event, independently of the payment consumer. */
@Component
@ConditionalOnProperty(prefix = "orders.projection", name = "enabled", havingValue = "true", matchIfMissing = true)
public class OrderProjectionConsumer {

    private final OrderEventParser parser;
    private final OrderProjector projector;

    public OrderProjectionConsumer(OrderEventParser parser, OrderProjector projector) {
        this.parser = parser;
        this.projector = projector;
    }

    @KafkaListener(id = "projection", topics = "${orders.topic}", groupId = "orders-projection")
    public void onEvent(ConsumerRecord<String, String> record) {
        projector.apply(parser.parse(record));
    }
}
