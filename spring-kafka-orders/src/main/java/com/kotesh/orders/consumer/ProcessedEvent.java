package com.kotesh.orders.consumer;

import jakarta.persistence.Column;
import jakarta.persistence.Embeddable;
import jakarta.persistence.EmbeddedId;
import jakarta.persistence.Entity;
import jakarta.persistence.Table;
import jakarta.persistence.Transient;
import java.io.Serializable;
import java.time.Instant;
import java.util.UUID;
import org.springframework.data.domain.Persistable;

/** An event a consumer has handled; the primary key makes a second insert fail. */
@Entity
@Table(name = "processed_events")
public class ProcessedEvent implements Persistable<ProcessedEvent.Key> {

    @Embeddable
    public record Key(@Column(name = "consumer", length = 64) String consumer,
                      @Column(name = "event_id") UUID eventId) implements Serializable {
    }

    @EmbeddedId
    private Key id;

    @Column(name = "processed_at", nullable = false)
    private Instant processedAt;

    @Transient
    private boolean isNew = true;

    protected ProcessedEvent() {
        // JPA
    }

    public ProcessedEvent(String consumer, UUID eventId, Instant processedAt) {
        this.id = new Key(consumer, eventId);
        this.processedAt = processedAt;
    }

    @Override
    public Key getId() {
        return id;
    }

    /** Always persist (never merge), so a duplicate is a key violation, not a silent update. */
    @Override
    public boolean isNew() {
        return isNew;
    }

    @jakarta.persistence.PostLoad
    void markLoaded() {
        this.isNew = false;
    }

    public Instant getProcessedAt() {
        return processedAt;
    }
}
