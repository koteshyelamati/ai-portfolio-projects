package com.kotesh.orders.dlt;

import static org.assertj.core.api.Assertions.assertThat;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.Optional;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.common.header.internals.RecordHeaders;
import org.apache.kafka.common.record.TimestampType;
import org.junit.jupiter.api.Test;
import org.springframework.kafka.support.KafkaHeaders;

class DeadLetterDescribeTest {

    private static ConsumerRecord<String, String> record(String value, RecordHeaders headers) {
        return new ConsumerRecord<>("orders.events.DLT", 2, 17L, 1_766_836_800_000L, TimestampType.CREATE_TIME,
                -1, -1, "order-1", value, headers, Optional.empty());
    }

    private static byte[] utf8(String s) {
        return s.getBytes(StandardCharsets.UTF_8);
    }

    @Test
    void readsSpringKafkasDeadLetterHeaders() {
        RecordHeaders headers = new RecordHeaders();
        headers.add("eventId", utf8("0c29de68-2aac-4dfe-8380-82d09364b05f"));
        headers.add("eventType", utf8("ORDER_PLACED"));
        headers.add(KafkaHeaders.DLT_ORIGINAL_TOPIC, utf8("orders.events"));
        headers.add(KafkaHeaders.DLT_ORIGINAL_PARTITION, ByteBuffer.allocate(4).putInt(2).array());
        headers.add(KafkaHeaders.DLT_ORIGINAL_OFFSET, ByteBuffer.allocate(8).putLong(41L).array());
        headers.add(KafkaHeaders.DLT_ORIGINAL_CONSUMER_GROUP, utf8("orders-payments"));
        headers.add(KafkaHeaders.DLT_EXCEPTION_FQCN, utf8("org.springframework.kafka.listener.ListenerExecutionFailedException"));
        headers.add(KafkaHeaders.DLT_EXCEPTION_CAUSE_FQCN, utf8("java.lang.IllegalStateException"));
        headers.add(KafkaHeaders.DLT_EXCEPTION_MESSAGE, utf8("provider down"));

        DeadLetter d = DeadLetterService.describe(record("{}", headers), null);

        assertThat(d.partition()).isEqualTo(2);
        assertThat(d.offset()).isEqualTo(17);
        assertThat(d.timestamp()).isEqualTo(Instant.ofEpochMilli(1_766_836_800_000L));
        assertThat(d.eventId()).isEqualTo("0c29de68-2aac-4dfe-8380-82d09364b05f");
        assertThat(d.eventType()).isEqualTo("ORDER_PLACED");
        assertThat(d.originalTopic()).isEqualTo("orders.events");
        assertThat(d.originalPartition()).isEqualTo(2);
        assertThat(d.originalOffset()).isEqualTo(41L);
        assertThat(d.originalGroup()).isEqualTo("orders-payments");
        assertThat(d.exceptionClass()).as("the cause, not the listener wrapper").isEqualTo("java.lang.IllegalStateException");
        assertThat(d.exceptionMessage()).isEqualTo("provider down");
        assertThat(d.replayedAt()).isNull();
    }

    @Test
    void missingOrMalformedHeadersAreNullAndLongValuesAreCut() {
        RecordHeaders headers = new RecordHeaders();
        headers.add(KafkaHeaders.DLT_ORIGINAL_PARTITION, new byte[] {1});
        Instant replayed = Instant.parse("2026-12-27T12:00:00Z");

        DeadLetter d = DeadLetterService.describe(record("x".repeat(5000), headers), replayed);

        assertThat(d.originalPartition()).isNull();
        assertThat(d.originalTopic()).isNull();
        assertThat(d.eventId()).isNull();
        assertThat(d.value()).hasSize(DeadLetter.MAX_VALUE_LENGTH + 1).endsWith("…");
        assertThat(d.replayedAt()).isEqualTo(replayed);
    }
}
