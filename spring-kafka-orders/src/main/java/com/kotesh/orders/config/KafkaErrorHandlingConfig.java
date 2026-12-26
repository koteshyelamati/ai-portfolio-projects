package com.kotesh.orders.config;

import com.kotesh.orders.consumer.InvalidEventException;
import com.kotesh.orders.domain.OrderNotFoundException;
import org.apache.kafka.common.TopicPartition;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.kafka.core.KafkaOperations;
import org.springframework.kafka.listener.DeadLetterPublishingRecoverer;
import org.springframework.kafka.listener.DefaultErrorHandler;
import org.springframework.util.backoff.FixedBackOff;

/**
 * Listener errors: retried with a fixed back-off, then published to {@code <topic>.DLT} on the
 * same partition and skipped, so one bad record doesn't block the partition. Records that can
 * never succeed go to the DLT without retries. Spring Boot wires this bean into the default
 * listener container factory.
 */
@Configuration
public class KafkaErrorHandlingConfig {

    @Bean
    DefaultErrorHandler kafkaErrorHandler(KafkaOperations<String, String> template, OrdersProperties properties) {
        DeadLetterPublishingRecoverer recoverer = new DeadLetterPublishingRecoverer(template,
                (record, ex) -> new TopicPartition(properties.deadLetterTopic(), record.partition()));
        var payments = properties.payments();
        DefaultErrorHandler handler = new DefaultErrorHandler(recoverer,
                new FixedBackOff(payments.retryInterval().toMillis(), payments.maxRetries()));
        handler.addNotRetryableExceptions(InvalidEventException.class, OrderNotFoundException.class);
        return handler;
    }
}
