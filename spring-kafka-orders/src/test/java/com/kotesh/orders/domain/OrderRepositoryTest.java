package com.kotesh.orders.domain;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.orm.jpa.DataJpaTest;
import org.springframework.boot.test.autoconfigure.orm.jpa.TestEntityManager;
import org.springframework.data.domain.PageRequest;

/** Runs the Flyway schema on H2 and checks the JPA mapping against it (ddl-auto=validate). */
@DataJpaTest
class OrderRepositoryTest {

    @Autowired
    OrderRepository orders;

    @Autowired
    TestEntityManager em;

    @Test
    void savesAndLoadsLinesInOrder() {
        Order order = Order.place("cust-1", "USD", List.of(
                new OrderLine("B", 1, new BigDecimal("2.00")),
                new OrderLine("A", 3, new BigDecimal("1.25"))), Instant.parse("2026-12-26T10:00:00Z"));
        order.recordIdempotencyKey("key-1", "abc");
        orders.saveAndFlush(order);
        em.clear();

        Order loaded = orders.findByIdempotencyKey("key-1").orElseThrow();
        assertThat(loaded.getLines()).extracting(OrderLine::getSku).containsExactly("B", "A");
        assertThat(loaded.getTotal()).isEqualByComparingTo("5.75");
        assertThat(loaded.getVersion()).isZero();
        assertThat(order.getVersion()).as("persisted, not merged").isZero();
        assertThat(orders.findByStatus(OrderStatus.PLACED, PageRequest.of(0, 10)).getTotalElements()).isEqualTo(1);
        assertThat(orders.findByStatus(OrderStatus.CANCELLED, PageRequest.of(0, 10))).isEmpty();
    }
}
