package com.kotesh.orders.api;

import com.kotesh.orders.api.OrderRequests.CancelRequest;
import com.kotesh.orders.api.OrderRequests.OrderResponse;
import com.kotesh.orders.api.OrderRequests.PageResponse;
import com.kotesh.orders.api.OrderRequests.PlaceOrderRequest;
import com.kotesh.orders.domain.Order;
import com.kotesh.orders.domain.OrderService;
import com.kotesh.orders.domain.OrderStatus;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import java.net.URI;
import java.util.UUID;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.servlet.support.ServletUriComponentsBuilder;

@RestController
@RequestMapping("/orders")
// No class-level @Validated: Spring MVC's built-in method validation reports parameter
// errors as HandlerMethodValidationException, which carries the parameter names.
public class OrderController {

    public static final String IDEMPOTENCY_KEY = "Idempotency-Key";
    public static final String REPLAYED = "Idempotent-Replayed";

    private final OrderService service;

    public OrderController(OrderService service) {
        this.service = service;
    }

    /**
     * 201 for a new order. With an Idempotency-Key, a retry of the same request returns the
     * original order with 200 and {@code Idempotent-Replayed: true}; the same key with a
     * different body is 422.
     */
    @PostMapping
    public ResponseEntity<OrderResponse> place(
            @RequestHeader(name = IDEMPOTENCY_KEY, required = false)
            @Size(min = 1, max = 100) @Pattern(regexp = "[\\x21-\\x7E]+", message = "must be printable ASCII without spaces")
            String idempotencyKey,
            @Valid @RequestBody PlaceOrderRequest request) {
        OrderService.PlaceResult result = service.place(request.toCommand(), idempotencyKey);
        OrderResponse body = OrderResponse.of(result.order());
        URI location = ServletUriComponentsBuilder.fromCurrentRequest().path("/{id}").buildAndExpand(body.id()).toUri();
        if (result.replayed()) {
            return ResponseEntity.ok().location(location).header(REPLAYED, "true").body(body);
        }
        return ResponseEntity.created(location).body(body);
    }

    @GetMapping("/{id}")
    public OrderResponse get(@PathVariable UUID id) {
        return OrderResponse.of(service.get(id));
    }

    /** Newest first. */
    @GetMapping
    public PageResponse<OrderResponse> list(
            @RequestParam(required = false) OrderStatus status,
            @RequestParam(defaultValue = "0") @Min(0) int page,
            @RequestParam(defaultValue = "20") @Min(1) @Max(100) int size) {
        Page<Order> result = service.list(status, PageRequest.of(page, size, Sort.by(Sort.Direction.DESC, "createdAt", "id")));
        return new PageResponse<>(result.map(OrderResponse::of).getContent(), page, size,
                result.getTotalElements(), result.getTotalPages());
    }

    @PostMapping("/{id}/cancel")
    public OrderResponse cancel(@PathVariable UUID id, @Valid @RequestBody(required = false) CancelRequest request) {
        return OrderResponse.of(service.cancel(id, request == null ? null : request.reason()));
    }
}
