package com.kotesh.orders.config;

import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import java.math.BigDecimal;
import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;
import org.springframework.validation.annotation.Validated;

@Validated
@ConfigurationProperties(prefix = "orders")
public record OrdersProperties(
        @NotBlank @DefaultValue("orders.events") String topic,
        @DefaultValue("3") @Min(1) int topicPartitions,
        @DefaultValue Outbox outbox,
        @DefaultValue Payments payments) {

    public String deadLetterTopic() {
        return topic + ".DLT";
    }

    /**
     * @param batchSize   rows read per relay run
     * @param sendTimeout how long to wait for the broker to ack one event
     */
    public record Outbox(
            @DefaultValue("true") boolean relayEnabled,
            @DefaultValue("100") @Min(1) int batchSize,
            @DefaultValue("10s") Duration sendTimeout,
            @DefaultValue("500ms") Duration pollInterval) {
    }

    /**
     * Payment simulation run by the consumer: orders above {@code declineAbove} are declined
     * (cancelled), anything else is confirmed.
     */
    public record Payments(
            @DefaultValue("true") boolean consumerEnabled,
            @DefaultValue("10000.00") BigDecimal declineAbove,
            @DefaultValue("3") @Min(0) int maxRetries,
            @DefaultValue("1s") Duration retryInterval) {
    }
}
