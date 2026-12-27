package com.kotesh.orders.consumer;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.kotesh.orders.outbox.OrderEvent;
import com.kotesh.orders.outbox.OutboxRelay;
import java.nio.charset.StandardCharsets;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.common.header.Header;
import org.springframework.stereotype.Component;

/**
 * Strict reading of an {@code orders.events} record, shared by every consumer: anything that can
 * never be processed is an {@link InvalidEventException}, which skips the retries. Unknown JSON
 * fields are ignored, so producers can add fields.
 */
@Component
public class OrderEventParser {

    private final ObjectMapper json;

    public OrderEventParser(ObjectMapper json) {
        this.json = json;
    }

    public OrderEvent parse(ConsumerRecord<String, String> record) {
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
