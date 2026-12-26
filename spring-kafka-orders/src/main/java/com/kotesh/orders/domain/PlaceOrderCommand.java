package com.kotesh.orders.domain;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.List;
import java.util.Locale;

public record PlaceOrderCommand(String customerId, String currency, List<Line> lines) {

    public record Line(String sku, int quantity, BigDecimal unitPrice) {
    }

    /**
     * SHA-256 over a canonical form of the request (trimmed ids, upper-case currency, prices
     * without trailing zeros), so "9.90" and "9.9" count as the same request on a retry.
     */
    public String fingerprint() {
        StringBuilder canonical = new StringBuilder()
                .append(customerId == null ? "" : customerId.trim()).append('|')
                .append(currency == null ? "" : currency.trim().toUpperCase(Locale.ROOT));
        for (Line line : lines == null ? List.<Line>of() : lines) {
            canonical.append('|').append(line.sku() == null ? "" : line.sku().trim())
                    .append('x').append(line.quantity())
                    .append('@').append(line.unitPrice() == null ? "" : line.unitPrice().stripTrailingZeros().toPlainString());
        }
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(canonical.toString().getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(digest);
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    public List<OrderLine> toOrderLines() {
        return lines.stream().map(l -> new OrderLine(l.sku(), l.quantity(), l.unitPrice())).toList();
    }
}
