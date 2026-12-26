package com.kotesh.orders.domain;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.util.List;
import org.junit.jupiter.api.Test;

class PlaceOrderCommandTest {

    private static PlaceOrderCommand command(String customer, String currency, String price, int qty) {
        return new PlaceOrderCommand(customer, currency, List.of(new PlaceOrderCommand.Line("SKU-1", qty, new BigDecimal(price))));
    }

    @Test
    void fingerprintIgnoresFormattingDifferences() {
        assertThat(command("cust-1", "eur", "9.90", 1).fingerprint())
                .isEqualTo(command(" cust-1 ", "EUR", "9.9", 1).fingerprint())
                .hasSize(64);
    }

    @Test
    void fingerprintChangesWithContent() {
        String base = command("cust-1", "EUR", "9.90", 1).fingerprint();
        assertThat(command("cust-2", "EUR", "9.90", 1).fingerprint()).isNotEqualTo(base);
        assertThat(command("cust-1", "USD", "9.90", 1).fingerprint()).isNotEqualTo(base);
        assertThat(command("cust-1", "EUR", "9.91", 1).fingerprint()).isNotEqualTo(base);
        assertThat(command("cust-1", "EUR", "9.90", 2).fingerprint()).isNotEqualTo(base);
    }

    @Test
    void lineOrderMatters() {
        var a = new PlaceOrderCommand.Line("A", 1, BigDecimal.ONE);
        var b = new PlaceOrderCommand.Line("B", 1, BigDecimal.ONE);
        assertThat(new PlaceOrderCommand("c", "EUR", List.of(a, b)).fingerprint())
                .isNotEqualTo(new PlaceOrderCommand("c", "EUR", List.of(b, a)).fingerprint());
    }
}
