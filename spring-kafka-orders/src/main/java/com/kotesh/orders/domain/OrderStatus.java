package com.kotesh.orders.domain;

/**
 * Order lifecycle. A placed order is either confirmed (payment captured) or cancelled;
 * a confirmed order can still be cancelled (refund). Cancelled is terminal.
 */
public enum OrderStatus {
    PLACED,
    CONFIRMED,
    CANCELLED;

    public boolean canMoveTo(OrderStatus target) {
        return switch (this) {
            case PLACED -> target == CONFIRMED || target == CANCELLED;
            case CONFIRMED -> target == CANCELLED;
            case CANCELLED -> false;
        };
    }
}
