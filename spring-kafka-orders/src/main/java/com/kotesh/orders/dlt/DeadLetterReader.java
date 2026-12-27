package com.kotesh.orders.dlt;

import com.kotesh.orders.config.OrdersProperties;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.Properties;
import org.apache.kafka.clients.consumer.Consumer;
import org.apache.kafka.clients.consumer.ConsumerConfig;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.common.TopicPartition;
import org.springframework.kafka.core.ConsumerFactory;
import org.springframework.stereotype.Component;

/**
 * Reads the dead-letter topic by position with a short-lived consumer: no consumer group, no
 * committed offsets, so reading never moves anything for the real listeners.
 */
@Component
public class DeadLetterReader {

    private static final Duration POLL = Duration.ofMillis(200);

    private final ConsumerFactory<String, String> consumers;
    private final OrdersProperties properties;
    private final Duration timeout;

    public DeadLetterReader(ConsumerFactory<String, String> consumers, OrdersProperties properties) {
        this.consumers = consumers;
        this.properties = properties;
        this.timeout = Duration.ofSeconds(5);
    }

    /** Records from {@code fromOffset} on (the partition's first offset if it was deleted), at most {@code limit}. */
    public List<ConsumerRecord<String, String>> read(int partition, long fromOffset, int limit) {
        TopicPartition tp = partition(partition);
        try (Consumer<String, String> consumer = open()) {
            consumer.assign(List.of(tp));
            long start = Math.max(fromOffset, consumer.beginningOffsets(List.of(tp)).get(tp));
            long end = consumer.endOffsets(List.of(tp)).get(tp);
            List<ConsumerRecord<String, String>> out = new ArrayList<>();
            if (start >= end) {
                return out;
            }
            consumer.seek(tp, start);
            Instant deadline = Instant.now().plus(timeout);
            while (out.size() < limit && consumer.position(tp) < end && Instant.now().isBefore(deadline)) {
                for (ConsumerRecord<String, String> record : consumer.poll(POLL).records(tp)) {
                    if (out.size() < limit) {
                        out.add(record);
                    }
                }
            }
            return out;
        }
    }

    public Optional<ConsumerRecord<String, String>> readOne(int partition, long offset) {
        return read(partition, offset, 1).stream().filter(r -> r.offset() == offset).findFirst();
    }

    private TopicPartition partition(int partition) {
        if (partition < 0 || partition >= properties.topicPartitions()) {
            throw new IllegalArgumentException("partition must be between 0 and " + (properties.topicPartitions() - 1));
        }
        return new TopicPartition(properties.deadLetterTopic(), partition);
    }

    private Consumer<String, String> open() {
        Properties overrides = new Properties();
        overrides.put(ConsumerConfig.ENABLE_AUTO_COMMIT_CONFIG, "false");
        overrides.put(ConsumerConfig.MAX_POLL_RECORDS_CONFIG, "100");
        return consumers.createConsumer(null, "dlt-reader", null, overrides);
    }
}
