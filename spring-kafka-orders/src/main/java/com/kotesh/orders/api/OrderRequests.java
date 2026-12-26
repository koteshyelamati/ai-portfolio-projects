package com.kotesh.orders.api;

import com.kotesh.orders.domain.Order;
import com.kotesh.orders.domain.PlaceOrderCommand;
import jakarta.validation.Valid;
import jakarta.validation.constraints.DecimalMin;
import jakarta.validation.constraints.Digits;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

/** Request and response bodies of the orders API. */
public final class OrderRequests {

    private OrderRequests() {
    }

    public record PlaceOrderRequest(
            @NotBlank @Size(max = 64) String customerId,
            @NotNull @Pattern(regexp = "[A-Za-z]{3}", message = "must be a 3-letter ISO 4217 code") String currency,
            @NotEmpty @Size(max = Order.MAX_LINES) List<@NotNull @Valid LineRequest> lines) {

        PlaceOrderCommand toCommand() {
            return new PlaceOrderCommand(customerId, currency,
                    lines.stream().map(l -> new PlaceOrderCommand.Line(l.sku(), l.quantity(), l.unitPrice())).toList());
        }
    }

    public record LineRequest(
            @NotBlank @Size(max = 64) String sku,
            @NotNull @Min(1) @Max(10_000) Integer quantity,
            @NotNull @DecimalMin("0.00") @Digits(integer = 10, fraction = 2) BigDecimal unitPrice) {
    }

    public record CancelRequest(@Size(max = 200) String reason) {
    }

    public record OrderResponse(
            UUID id,
            String customerId,
            String status,
            String currency,
            BigDecimal total,
            List<LineResponse> lines,
            String cancelReason,
            Instant createdAt,
            Instant updatedAt,
            long version) {

        static OrderResponse of(Order order) {
            return new OrderResponse(order.getId(), order.getCustomerId(), order.getStatus().name(),
                    order.getCurrency(), order.getTotal(),
                    order.getLines().stream().map(l -> new LineResponse(l.getSku(), l.getQuantity(), l.getUnitPrice(),
                            l.lineTotal())).toList(),
                    order.getCancelReason(), order.getCreatedAt(), order.getUpdatedAt(), order.getVersion());
        }
    }

    public record LineResponse(String sku, int quantity, BigDecimal unitPrice, BigDecimal lineTotal) {
    }

    public record PageResponse<T>(List<T> items, int page, int size, long totalItems, int totalPages) {
    }
}
