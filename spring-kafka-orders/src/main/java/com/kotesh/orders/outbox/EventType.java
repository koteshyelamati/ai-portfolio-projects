package com.kotesh.orders.outbox;

/** Event types on the orders topic; the value is also sent in the {@code eventType} header. */
public enum EventType {
    ORDER_PLACED,
    ORDER_CONFIRMED,
    ORDER_CANCELLED
}
