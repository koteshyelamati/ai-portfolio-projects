package com.kotesh.orders.consumer;

/** A record that can never be processed (bad JSON, missing fields); not retried. */
public class InvalidEventException extends RuntimeException {

    public InvalidEventException(String message, Throwable cause) {
        super(message, cause);
    }

    public InvalidEventException(String message) {
        super(message);
    }
}
