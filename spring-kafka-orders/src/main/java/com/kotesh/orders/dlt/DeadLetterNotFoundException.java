package com.kotesh.orders.dlt;

public class DeadLetterNotFoundException extends RuntimeException {

    public DeadLetterNotFoundException(int partition, long offset) {
        super("No record at offset " + offset + " of dead-letter partition " + partition);
    }
}
