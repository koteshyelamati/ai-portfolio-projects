package com.kotesh.orders.api.admin;

import com.kotesh.orders.config.OrdersProperties;
import com.kotesh.orders.dlt.DeadLetter;
import com.kotesh.orders.dlt.DeadLetterService;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotNull;
import java.util.List;
import org.springframework.boot.autoconfigure.condition.ConditionalOnExpression;
import org.springframework.boot.web.servlet.FilterRegistrationBean;
import org.springframework.context.annotation.Bean;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * Dead-letter inspection and replay. Only registered when {@code orders.admin.token} is set,
 * so without it {@code /admin/**} is a plain 404.
 */
@RestController
@RequestMapping("/admin/dlt")
@ConditionalOnExpression("'${orders.admin.token:}' != ''")
public class DeadLetterController {

    public record ReplayRequest(@NotNull @Min(0) Integer partition, @NotNull @Min(0) Long offset) {
    }

    public record DeadLetterPage(String topic, int partition, List<DeadLetter> records, Long nextOffset) {
    }

    private final DeadLetterService service;
    private final OrdersProperties properties;

    public DeadLetterController(DeadLetterService service, OrdersProperties properties) {
        this.service = service;
        this.properties = properties;
    }

    @Bean
    static FilterRegistrationBean<AdminTokenFilter> adminTokenFilter(OrdersProperties properties) {
        FilterRegistrationBean<AdminTokenFilter> registration =
                new FilterRegistrationBean<>(new AdminTokenFilter(properties.admin().token()));
        registration.addUrlPatterns("/admin/*");
        return registration;
    }

    @GetMapping
    public DeadLetterPage list(@RequestParam(defaultValue = "0") @Min(0) int partition,
                               @RequestParam(defaultValue = "0") @Min(0) long offset,
                               @RequestParam(defaultValue = "20") @Min(1) @Max(100) int limit) {
        List<DeadLetter> records = service.list(partition, offset, limit);
        Long next = records.size() < limit ? null : records.get(records.size() - 1).offset() + 1;
        return new DeadLetterPage(properties.deadLetterTopic(), partition, records, next);
    }

    @PostMapping("/replay")
    public DeadLetter replay(@Valid @RequestBody ReplayRequest request) {
        return service.replay(request.partition(), request.offset());
    }
}
