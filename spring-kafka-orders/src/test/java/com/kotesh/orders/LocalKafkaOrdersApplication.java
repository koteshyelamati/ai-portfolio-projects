package com.kotesh.orders;

import org.springframework.kafka.test.EmbeddedKafkaKraftBroker;

/**
 * Runs the service against an in-process Kafka broker and the in-memory H2 database, for
 * machines without Docker: {@code mvn spring-boot:test-run}.
 */
public final class LocalKafkaOrdersApplication {

    private LocalKafkaOrdersApplication() {
    }

    public static void main(String[] args) {
        EmbeddedKafkaKraftBroker broker = new EmbeddedKafkaKraftBroker(1, 3, "orders.events", "orders.events.DLT");
        broker.afterPropertiesSet();
        Runtime.getRuntime().addShutdownHook(new Thread(broker::destroy));
        System.setProperty("spring.kafka.bootstrap-servers", broker.getBrokersAsString());
        OrdersApplication.main(args);
    }
}
