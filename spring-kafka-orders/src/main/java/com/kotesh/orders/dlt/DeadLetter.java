package com.kotesh.orders.dlt;

import java.time.Instant;

/**
 * A record on the dead-letter topic with the details Spring Kafka's
 * {@code DeadLetterPublishingRecoverer} put in its {@code kafka_dlt-*} headers.
 *
 * @param replayedAt when the record was re-published, or {@code null}
 */
public record DeadLetter(
        int partition,
        long offset,
        Instant timestamp,
        String key,
        String value,
        String eventId,
        String eventType,
        String originalTopic,
        Integer originalPartition,
        Long originalOffset,
        String originalGroup,
        String exceptionClass,
        String exceptionMessage,
        Instant replayedAt) {

    /** Values longer than this are cut in listings (the replay always sends the whole record). */
    public static final int MAX_VALUE_LENGTH = 2000;
}
