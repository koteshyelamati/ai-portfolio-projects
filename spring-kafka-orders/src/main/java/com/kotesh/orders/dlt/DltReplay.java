package com.kotesh.orders.dlt;

import jakarta.persistence.Column;
import jakarta.persistence.Embeddable;
import jakarta.persistence.EmbeddedId;
import jakarta.persistence.Entity;
import jakarta.persistence.PostLoad;
import jakarta.persistence.Table;
import jakarta.persistence.Transient;
import java.io.Serializable;
import java.time.Instant;
import java.util.UUID;
import org.springframework.data.domain.Persistable;

/** A dead-letter record that was re-published; keyed by its position on the DLT. */
@Entity
@Table(name = "dlt_replays")
public class DltReplay implements Persistable<DltReplay.Position> {

    @Embeddable
    public record Position(@Column(name = "dlt_partition") int partition,
                           @Column(name = "dlt_offset") long offset) implements Serializable {
    }

    @EmbeddedId
    private Position id;

    @Column(name = "event_id")
    private UUID eventId;

    @Column(name = "target_topic", nullable = false)
    private String targetTopic;

    @Column(name = "replayed_at", nullable = false)
    private Instant replayedAt;

    @Transient
    private boolean isNew = true;

    protected DltReplay() {
        // JPA
    }

    public DltReplay(Position id, UUID eventId, String targetTopic, Instant replayedAt) {
        this.id = id;
        this.eventId = eventId;
        this.targetTopic = targetTopic;
        this.replayedAt = replayedAt;
    }

    @Override
    public Position getId() {
        return id;
    }

    /** Always insert, so a second replay of the same record is a key violation. */
    @Override
    public boolean isNew() {
        return isNew;
    }

    @PostLoad
    void markLoaded() {
        isNew = false;
    }

    public UUID getEventId() {
        return eventId;
    }

    public String getTargetTopic() {
        return targetTopic;
    }

    public Instant getReplayedAt() {
        return replayedAt;
    }
}
