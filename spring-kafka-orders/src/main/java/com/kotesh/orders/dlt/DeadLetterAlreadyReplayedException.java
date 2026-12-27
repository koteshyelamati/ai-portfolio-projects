package com.kotesh.orders.dlt;

import java.time.Instant;

public class DeadLetterAlreadyReplayedException extends RuntimeException {

    private final transient Instant replayedAt;

    public DeadLetterAlreadyReplayedException(int partition, long offset, Instant replayedAt) {
        super("Dead-letter record " + partition + "/" + offset + " was already replayed"
                + (replayedAt == null ? "" : " at " + replayedAt));
        this.replayedAt = replayedAt;
    }

    public Instant getReplayedAt() {
        return replayedAt;
    }
}
