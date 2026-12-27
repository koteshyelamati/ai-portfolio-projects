package com.kotesh.orders.projection;

import com.kotesh.orders.outbox.OrderEvent;
import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.PostLoad;
import jakarta.persistence.PostPersist;
import jakarta.persistence.Table;
import jakarta.persistence.Transient;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;
import org.springframework.data.domain.Persistable;

/** One row per order in the projection: the latest snapshot seen, by order version. */
@Entity
@Table(name = "order_summaries")
public class OrderSummary implements Persistable<UUID> {

    @Id
    @Column(name = "order_id")
    private UUID orderId;

    @Column(name = "customer_id", nullable = false, length = 64)
    private String customerId;

    @Column(nullable = false, length = 16)
    private String status;

    @Column(nullable = false, length = 3)
    private String currency;

    @Column(nullable = false, precision = 12, scale = 2)
    private BigDecimal total;

    @Column(name = "line_count", nullable = false)
    private int lineCount;

    @Column(name = "order_version", nullable = false)
    private long orderVersion;

    @Column(name = "last_event_id", nullable = false)
    private UUID lastEventId;

    @Column(name = "occurred_at", nullable = false)
    private Instant occurredAt;

    @Column(name = "projected_at", nullable = false)
    private Instant projectedAt;

    @Transient
    private boolean isNew = true;

    protected OrderSummary() {
        // JPA
    }

    static OrderSummary from(OrderEvent event, Instant now) {
        OrderSummary summary = new OrderSummary();
        summary.orderId = event.orderId();
        summary.apply(event, now);
        return summary;
    }

    /** Copies the snapshot; the caller has checked that it is newer. */
    void apply(OrderEvent event, Instant now) {
        this.customerId = event.customerId();
        this.status = event.status();
        this.currency = event.currency();
        this.total = event.total();
        this.lineCount = event.lines() == null ? 0 : event.lines().size();
        this.orderVersion = event.orderVersion();
        this.lastEventId = event.eventId();
        this.occurredAt = event.occurredAt();
        this.projectedAt = now;
    }

    @Override
    public UUID getId() {
        return orderId;
    }

    /** New rows are always inserted, so two first snapshots racing is a key violation (retried). */
    @Override
    public boolean isNew() {
        return isNew;
    }

    @PostLoad
    @PostPersist
    void markStored() {
        isNew = false;
    }

    public UUID getOrderId() {
        return orderId;
    }

    public String getCustomerId() {
        return customerId;
    }

    public String getStatus() {
        return status;
    }

    public String getCurrency() {
        return currency;
    }

    public BigDecimal getTotal() {
        return total;
    }

    public int getLineCount() {
        return lineCount;
    }

    public long getOrderVersion() {
        return orderVersion;
    }

    public UUID getLastEventId() {
        return lastEventId;
    }

    public Instant getOccurredAt() {
        return occurredAt;
    }

    public Instant getProjectedAt() {
        return projectedAt;
    }
}
