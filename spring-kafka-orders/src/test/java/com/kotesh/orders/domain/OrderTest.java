package com.kotesh.orders.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.Collections;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

class OrderTest {

    private static final Instant T0 = Instant.parse("2026-12-26T10:00:00Z");
    private static final Instant T1 = T0.plusSeconds(60);

    private static Order sample() {
        return Order.place("cust-1", "eur", List.of(
                new OrderLine("SKU-1", 2, new BigDecimal("9.99")),
                new OrderLine("SKU-2", 1, new BigDecimal("0.5"))), T0);
    }

    @Test
    void placeComputesTotalAndNormalisesFields() {
        Order order = sample();
        assertThat(order.getStatus()).isEqualTo(OrderStatus.PLACED);
        assertThat(order.getCurrency()).isEqualTo("EUR");
        assertThat(order.getTotal()).isEqualByComparingTo("20.48");
        assertThat(order.getTotal().scale()).isEqualTo(2);
        assertThat(order.getLines().get(1).getUnitPrice()).isEqualTo(new BigDecimal("0.50"));
        assertThat(order.getCreatedAt()).isEqualTo(T0);
        assertThat(order.getId()).isNotNull();
    }

    @Test
    void placeRejectsBadInput() {
        List<OrderLine> lines = List.of(new OrderLine("A", 1, BigDecimal.ONE));
        assertThatThrownBy(() -> Order.place(" ", "EUR", lines, T0)).hasMessageContaining("customerId");
        assertThatThrownBy(() -> Order.place("c", "EURO", lines, T0)).hasMessageContaining("currency");
        assertThatThrownBy(() -> Order.place("c", "EUR", List.of(), T0)).hasMessageContaining("at least one");
        List<OrderLine> tooMany = Collections.nCopies(Order.MAX_LINES + 1, lines.get(0));
        assertThatThrownBy(() -> Order.place("c", "EUR", tooMany, T0)).hasMessageContaining("at most");
    }

    @Test
    void lineRejectsBadValues() {
        assertThatThrownBy(() -> new OrderLine("A", 0, BigDecimal.ONE)).hasMessageContaining("quantity");
        assertThatThrownBy(() -> new OrderLine("A", 1, new BigDecimal("-1"))).hasMessageContaining("unitPrice");
        assertThatThrownBy(() -> new OrderLine("A", 1, new BigDecimal("1.005"))).hasMessageContaining("decimal");
        assertThat(new OrderLine("A", 1, new BigDecimal("1.500")).getUnitPrice()).isEqualTo(new BigDecimal("1.50"));
    }

    @Test
    void confirmThenCancel() {
        Order order = sample();
        order.confirm(T1);
        assertThat(order.getStatus()).isEqualTo(OrderStatus.CONFIRMED);
        assertThat(order.getUpdatedAt()).isEqualTo(T1);
        order.cancel("  customer request ", T1);
        assertThat(order.getStatus()).isEqualTo(OrderStatus.CANCELLED);
        assertThat(order.getCancelReason()).isEqualTo("customer request");
    }

    @Test
    void cancelledOrderCannotBeConfirmedOrCancelledAgain() {
        Order order = sample();
        order.cancel(null, T1);
        assertThatThrownBy(() -> order.confirm(T1))
                .isInstanceOf(IllegalOrderTransitionException.class)
                .hasMessageContaining("CANCELLED to CONFIRMED");
        assertThatThrownBy(() -> order.cancel("again", T1)).isInstanceOf(IllegalOrderTransitionException.class);
        assertThat(order.getCancelReason()).isNull();
    }

    @ParameterizedTest
    @CsvSource({
        "PLACED,CONFIRMED,true", "PLACED,CANCELLED,true", "PLACED,PLACED,false",
        "CONFIRMED,CANCELLED,true", "CONFIRMED,PLACED,false", "CONFIRMED,CONFIRMED,false",
        "CANCELLED,PLACED,false", "CANCELLED,CONFIRMED,false", "CANCELLED,CANCELLED,false"
    })
    void transitionTable(OrderStatus from, OrderStatus to, boolean allowed) {
        assertThat(from.canMoveTo(to)).isEqualTo(allowed);
    }
}
