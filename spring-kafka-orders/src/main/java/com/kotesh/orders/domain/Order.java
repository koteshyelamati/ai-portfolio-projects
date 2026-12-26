package com.kotesh.orders.domain;

import jakarta.persistence.CollectionTable;
import jakarta.persistence.Column;
import jakarta.persistence.ElementCollection;
import jakarta.persistence.Entity;
import jakarta.persistence.EnumType;
import jakarta.persistence.Enumerated;
import jakarta.persistence.FetchType;
import jakarta.persistence.Id;
import jakarta.persistence.JoinColumn;
import jakarta.persistence.OrderColumn;
import jakarta.persistence.Table;
import jakarta.persistence.Version;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.UUID;
import java.util.regex.Pattern;

@Entity
@Table(name = "orders")
public class Order {

    public static final int MAX_LINES = 100;
    private static final Pattern CURRENCY = Pattern.compile("[A-Z]{3}");

    @Id
    private UUID id;

    @Column(name = "customer_id", nullable = false, length = 64)
    private String customerId;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false, length = 16)
    private OrderStatus status;

    @Column(nullable = false, length = 3)
    private String currency;

    @Column(nullable = false, precision = 12, scale = 2)
    private BigDecimal total;

    @ElementCollection(fetch = FetchType.EAGER)
    @CollectionTable(name = "order_lines", joinColumns = @JoinColumn(name = "order_id"))
    @OrderColumn(name = "line_no")
    private List<OrderLine> lines = new ArrayList<>();

    @Column(name = "idempotency_key", length = 100, unique = true)
    private String idempotencyKey;

    @Column(name = "request_hash", length = 64)
    private String requestHash;

    @Column(name = "cancel_reason", length = 200)
    private String cancelReason;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    /**
     * Wrapper type on purpose: with an assigned UUID id, Spring Data decides "new" from a
     * null version, so {@code save} persists instead of doing a select + merge.
     */
    @Version
    private Long version;

    protected Order() {
        // JPA
    }

    public static Order place(String customerId, String currency, List<OrderLine> lines, Instant now) {
        if (customerId == null || customerId.isBlank()) {
            throw new IllegalArgumentException("customerId is required");
        }
        if (currency == null || !CURRENCY.matcher(currency.toUpperCase(Locale.ROOT)).matches()) {
            throw new IllegalArgumentException("currency must be a 3-letter ISO code");
        }
        if (lines == null || lines.isEmpty()) {
            throw new IllegalArgumentException("an order needs at least one line");
        }
        if (lines.size() > MAX_LINES) {
            throw new IllegalArgumentException("an order has at most " + MAX_LINES + " lines");
        }
        Order order = new Order();
        order.id = UUID.randomUUID();
        order.customerId = customerId.trim();
        order.currency = currency.toUpperCase(Locale.ROOT);
        order.lines = new ArrayList<>(lines);
        order.total = lines.stream().map(OrderLine::lineTotal).reduce(BigDecimal.ZERO, BigDecimal::add).setScale(2);
        order.status = OrderStatus.PLACED;
        order.createdAt = now;
        order.updatedAt = now;
        return order;
    }

    /** Payment captured. */
    public void confirm(Instant now) {
        moveTo(OrderStatus.CONFIRMED, now);
    }

    public void cancel(String reason, Instant now) {
        moveTo(OrderStatus.CANCELLED, now);
        this.cancelReason = reason == null || reason.isBlank() ? null : reason.trim();
    }

    private void moveTo(OrderStatus target, Instant now) {
        if (!status.canMoveTo(target)) {
            throw new IllegalOrderTransitionException(id, status, target);
        }
        this.status = target;
        this.updatedAt = now;
    }

    public void recordIdempotencyKey(String key, String hash) {
        this.idempotencyKey = key;
        this.requestHash = hash;
    }

    public UUID getId() {
        return id;
    }

    public String getCustomerId() {
        return customerId;
    }

    public OrderStatus getStatus() {
        return status;
    }

    public String getCurrency() {
        return currency;
    }

    public BigDecimal getTotal() {
        return total;
    }

    public List<OrderLine> getLines() {
        return Collections.unmodifiableList(lines);
    }

    public String getIdempotencyKey() {
        return idempotencyKey;
    }

    public String getRequestHash() {
        return requestHash;
    }

    public String getCancelReason() {
        return cancelReason;
    }

    public Instant getCreatedAt() {
        return createdAt;
    }

    public Instant getUpdatedAt() {
        return updatedAt;
    }

    public Long getVersion() {
        return version;
    }
}
