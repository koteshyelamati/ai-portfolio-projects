package com.kotesh.orders.api;

import com.kotesh.orders.projection.OrderSummary;
import com.kotesh.orders.projection.OrderSummaryRepository;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.Size;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.UUID;
import org.springframework.data.domain.PageRequest;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * A customer's orders from the projection. Eventually consistent: an order shows up once its
 * event has been relayed and projected (normally well under a second).
 */
@RestController
public class CustomerOrdersController {

    public record Summary(UUID orderId, String status, String currency, BigDecimal total, int lineCount,
                          long orderVersion, Instant updatedAt) {

        static Summary of(OrderSummary s) {
            return new Summary(s.getOrderId(), s.getStatus(), s.getCurrency(), s.getTotal(), s.getLineCount(),
                    s.getOrderVersion(), s.getOccurredAt());
        }
    }

    public record CustomerOrders(String customerId, Map<String, Long> countsByStatus, List<Summary> orders) {
    }

    private final OrderSummaryRepository summaries;

    public CustomerOrdersController(OrderSummaryRepository summaries) {
        this.summaries = summaries;
    }

    @GetMapping("/customers/{customerId}/orders")
    @Transactional(readOnly = true)
    public CustomerOrders orders(@PathVariable @Size(max = 64) String customerId,
                                 @RequestParam(defaultValue = "20") @Min(1) @Max(100) int limit) {
        Map<String, Long> counts = new TreeMap<>();
        summaries.countByStatus(customerId).forEach(c -> counts.put(c.getStatus(), c.getOrders()));
        List<Summary> orders = summaries.findByCustomerIdOrderByOccurredAtDesc(customerId, PageRequest.of(0, limit))
                .stream().map(Summary::of).toList();
        return new CustomerOrders(customerId, counts, orders);
    }
}
