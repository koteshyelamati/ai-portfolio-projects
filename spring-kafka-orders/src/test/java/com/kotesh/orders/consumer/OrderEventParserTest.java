package com.kotesh.orders.consumer;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verifyNoInteractions;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.json.JsonMapper;
import com.kotesh.orders.outbox.EventType;
import com.kotesh.orders.outbox.OutboxRelay;
import java.nio.charset.StandardCharsets;
import java.util.UUID;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.junit.jupiter.api.Test;

class OrderEventParserTest {

    private final ObjectMapper json = JsonMapper.builder().findAndAddModules()
            .disable(com.fasterxml.jackson.databind.DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES).build();
    private final PaymentHandler handler = mock(PaymentHandler.class);
    private final OrderEventParser parser = new OrderEventParser(json);
    private final PaymentConsumer consumer = new PaymentConsumer(parser, handler,
            new com.kotesh.orders.metrics.OrdersMetrics(new io.micrometer.core.instrument.simple.SimpleMeterRegistry()));

    private static ConsumerRecord<String, String> record(String value) {
        return new ConsumerRecord<>("orders.events", 0, 7L, "key", value);
    }

    private static String event(UUID eventId, String type) {
        return """
                {"eventId":"%s","type":"%s","orderId":"%s","orderVersion":0,"customerId":"c","status":"PLACED",
                 "currency":"EUR","total":1.00,"lines":[],"occurredAt":"2026-12-26T10:00:00Z","addedLater":true}"""
                .formatted(eventId, type, UUID.randomUUID());
    }

    @Test
    void readsAnEventAndToleratesUnknownFields() {
        UUID id = UUID.randomUUID();
        var parsed = parser.parse(record(event(id, "ORDER_PLACED")));
        assertThat(parsed.eventId()).isEqualTo(id);
        assertThat(parsed.type()).isEqualTo(EventType.ORDER_PLACED);
    }

    @Test
    void rejectsRecordsThatCanNeverBeProcessed() {
        assertThatThrownBy(() -> parser.parse(record(null))).isInstanceOf(InvalidEventException.class);
        assertThatThrownBy(() -> parser.parse(record("not json"))).isInstanceOf(InvalidEventException.class)
                .hasMessageContaining("offset 7");
        assertThatThrownBy(() -> parser.parse(record("{\"type\":\"ORDER_PLACED\"}")))
                .isInstanceOf(InvalidEventException.class).hasMessageContaining("lacks");
        assertThatThrownBy(() -> parser.parse(record(event(UUID.randomUUID(), "ORDER_SHIPPED"))))
                .isInstanceOf(InvalidEventException.class);
    }

    @Test
    void rejectsAHeaderThatDisagreesWithThePayload() {
        var r = record(event(UUID.randomUUID(), "ORDER_PLACED"));
        r.headers().add(OutboxRelay.HEADER_EVENT_ID, UUID.randomUUID().toString().getBytes(StandardCharsets.UTF_8));
        assertThatThrownBy(() -> parser.parse(r)).hasMessageContaining("header");
    }

    @Test
    void ignoresEventsOtherThanOrderPlaced() {
        consumer.onEvent(record(event(UUID.randomUUID(), "ORDER_CONFIRMED")));
        verifyNoInteractions(handler);
    }
}
