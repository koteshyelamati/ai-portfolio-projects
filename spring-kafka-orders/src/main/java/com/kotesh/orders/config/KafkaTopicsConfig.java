package com.kotesh.orders.config;

import org.apache.kafka.clients.admin.NewTopic;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.kafka.config.TopicBuilder;

@Configuration
public class KafkaTopicsConfig {

    @Bean
    NewTopic ordersTopic(OrdersProperties properties) {
        return TopicBuilder.name(properties.topic()).partitions(properties.topicPartitions()).build();
    }

    /** Same partition count, so a dead-lettered record keeps its partition. */
    @Bean
    NewTopic ordersDeadLetterTopic(OrdersProperties properties) {
        return TopicBuilder.name(properties.deadLetterTopic()).partitions(properties.topicPartitions()).build();
    }
}
