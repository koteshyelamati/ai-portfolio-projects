package com.kotesh.orders.dlt;

import com.kotesh.orders.config.OrdersProperties;
import com.kotesh.orders.metrics.OrdersMetrics;
import com.kotesh.orders.outbox.OutboxRelay;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.time.Clock;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.function.Function;
import java.util.stream.Collectors;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.header.Header;
import org.apache.kafka.common.header.Headers;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.kafka.core.KafkaOperations;
import org.springframework.kafka.support.KafkaHeaders;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * Lists dead-letter records and re-publishes one to the topic it came from. Each record is
 * replayed at most once ({@code dlt_replays}); the replayed record keeps its key, value and
 * {@code eventId}, so a consumer that already handled the event (e.g. it was dead-lettered
 * after a commit that did go through) skips it on its processed-events check. Every consumer
 * group reads the replayed record, not just the one that failed: payments skip it by
 * {@code eventId}, the projection drops it as a stale snapshot.
 */
@Service
public class DeadLetterService {

    /** Header on a replayed record: {@code <dlt partition>/<dlt offset>}. */
    public static final String HEADER_REPLAYED_FROM = "replayedFromDlt";

    private static final Logger log = LoggerFactory.getLogger(DeadLetterService.class);

    private final DeadLetterReader reader;
    private final DltReplayRepository replays;
    private final KafkaOperations<String, String> kafka;
    private final OrdersProperties properties;
    private final OrdersMetrics metrics;
    private final Clock clock;

    public DeadLetterService(DeadLetterReader reader, DltReplayRepository replays, KafkaOperations<String, String> kafka,
                             OrdersProperties properties, OrdersMetrics metrics, Clock clock) {
        this.reader = reader;
        this.replays = replays;
        this.kafka = kafka;
        this.properties = properties;
        this.metrics = metrics;
        this.clock = clock;
    }

    @Transactional(readOnly = true)
    public List<DeadLetter> list(int partition, long fromOffset, int limit) {
        List<ConsumerRecord<String, String>> records = reader.read(partition, fromOffset, limit);
        Map<DltReplay.Position, Instant> replayed = replays.findByIdIn(records.stream()
                        .map(r -> new DltReplay.Position(r.partition(), r.offset())).toList())
                .stream().collect(Collectors.toMap(DltReplay::getId, DltReplay::getReplayedAt));
        return records.stream()
                .map(r -> describe(r, replayed.get(new DltReplay.Position(r.partition(), r.offset()))))
                .toList();
    }

    /**
     * Re-publishes the record and waits for the broker's ack. The replay row is inserted first
     * and committed only after the ack, so a failed send leaves the record replayable and two
     * concurrent replays of one record publish it once.
     */
    @Transactional
    public DeadLetter replay(int partition, long offset) {
        ConsumerRecord<String, String> record = reader.readOne(partition, offset)
                .orElseThrow(() -> new DeadLetterNotFoundException(partition, offset));
        DltReplay.Position position = new DltReplay.Position(partition, offset);
        replays.findById(position).ifPresent(existing -> {
            throw new DeadLetterAlreadyReplayedException(partition, offset, existing.getReplayedAt());
        });

        String target = text(record.headers(), KafkaHeaders.DLT_ORIGINAL_TOPIC);
        if (target == null || target.isBlank()) {
            target = properties.topic();
        }
        String eventId = text(record.headers(), OutboxRelay.HEADER_EVENT_ID);
        Instant now = clock.instant();
        try {
            replays.saveAndFlush(new DltReplay(position, parseUuid(eventId), target, now));
        } catch (DataIntegrityViolationException e) {
            // another request replayed it between our check and the insert
            throw new DeadLetterAlreadyReplayedException(partition, offset, null);
        }

        ProducerRecord<String, String> out = new ProducerRecord<>(target, record.key(), record.value());
        copy(record.headers(), out.headers(), OutboxRelay.HEADER_EVENT_ID);
        copy(record.headers(), out.headers(), OutboxRelay.HEADER_EVENT_TYPE);
        out.headers().add(HEADER_REPLAYED_FROM, (partition + "/" + offset).getBytes(StandardCharsets.UTF_8));
        try {
            kafka.send(out).get(properties.outbox().sendTimeout().toMillis(), TimeUnit.MILLISECONDS);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException("interrupted while replaying " + partition + "/" + offset, e);
        } catch (ExecutionException | TimeoutException e) {
            throw new IllegalStateException("could not publish " + partition + "/" + offset + " to " + target, e);
        }
        metrics.dltReplayed();
        log.info("Replayed dead-letter record {}/{} (event {}) to {}", partition, offset, eventId, target);
        return describe(record, now);
    }

    static DeadLetter describe(ConsumerRecord<String, String> r, Instant replayedAt) {
        Headers h = r.headers();
        String value = r.value();
        if (value != null && value.length() > DeadLetter.MAX_VALUE_LENGTH) {
            value = value.substring(0, DeadLetter.MAX_VALUE_LENGTH) + "…";
        }
        return new DeadLetter(r.partition(), r.offset(), Instant.ofEpochMilli(r.timestamp()), r.key(), value,
                text(h, OutboxRelay.HEADER_EVENT_ID), text(h, OutboxRelay.HEADER_EVENT_TYPE),
                text(h, KafkaHeaders.DLT_ORIGINAL_TOPIC),
                number(h, KafkaHeaders.DLT_ORIGINAL_PARTITION, b -> ByteBuffer.wrap(b).getInt()),
                number(h, KafkaHeaders.DLT_ORIGINAL_OFFSET, b -> ByteBuffer.wrap(b).getLong()),
                text(h, KafkaHeaders.DLT_ORIGINAL_CONSUMER_GROUP),
                text(h, KafkaHeaders.DLT_EXCEPTION_CAUSE_FQCN) != null
                        ? text(h, KafkaHeaders.DLT_EXCEPTION_CAUSE_FQCN) : text(h, KafkaHeaders.DLT_EXCEPTION_FQCN),
                text(h, KafkaHeaders.DLT_EXCEPTION_MESSAGE),
                replayedAt);
    }

    private static String text(Headers headers, String name) {
        Header header = headers.lastHeader(name);
        return header == null || header.value() == null ? null : new String(header.value(), StandardCharsets.UTF_8);
    }

    /** Spring Kafka writes partition as 4 bytes and offset as 8; anything else is reported as unknown. */
    private static <T> T number(Headers headers, String name, Function<byte[], T> decode) {
        Header header = headers.lastHeader(name);
        if (header == null || header.value() == null) {
            return null;
        }
        try {
            return decode.apply(header.value());
        } catch (RuntimeException e) {
            return null;
        }
    }

    private static void copy(Headers from, Headers to, String name) {
        Header header = from.lastHeader(name);
        if (header != null) {
            to.add(name, header.value());
        }
    }

    private static UUID parseUuid(String value) {
        try {
            return value == null ? null : UUID.fromString(value);
        } catch (IllegalArgumentException e) {
            return null;
        }
    }
}
