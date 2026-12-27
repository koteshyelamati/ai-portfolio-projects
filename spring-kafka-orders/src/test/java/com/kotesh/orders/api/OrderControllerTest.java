package com.kotesh.orders.api;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.hasSize;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.kotesh.orders.outbox.EventType;
import com.kotesh.orders.outbox.OutboxEvent;
import com.kotesh.orders.outbox.OutboxRepository;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

@SpringBootTest(properties = {
    "orders.outbox.relay-enabled=false",
    "orders.payments.consumer-enabled=false",
    "orders.projection.enabled=false",
    "spring.kafka.admin.auto-create=false"
})
@AutoConfigureMockMvc
class OrderControllerTest {

    private static final String BODY = """
            {"customerId":"cust-1","currency":"eur","lines":[
              {"sku":"SKU-1","quantity":2,"unitPrice":9.99},
              {"sku":"SKU-2","quantity":1,"unitPrice":0.5}]}""";

    @Autowired
    MockMvc mvc;

    @Autowired
    ObjectMapper json;

    @Autowired
    OutboxRepository outbox;

    @Autowired
    JdbcTemplate jdbc;

    @BeforeEach
    void clean() {
        jdbc.update("delete from outbox");
        jdbc.update("delete from order_lines");
        jdbc.update("delete from orders");
    }

    private JsonNode place(String body, String key, int expectedStatus) throws Exception {
        var request = post("/orders").contentType(MediaType.APPLICATION_JSON).content(body);
        if (key != null) {
            request.header(OrderController.IDEMPOTENCY_KEY, key);
        }
        MvcResult result = mvc.perform(request).andExpect(status().is(expectedStatus)).andReturn();
        return json.readTree(result.getResponse().getContentAsString());
    }

    @Test
    void placeReturns201WithLocationAndWritesOneOutboxEvent() throws Exception {
        MvcResult result = mvc.perform(post("/orders").contentType(MediaType.APPLICATION_JSON).content(BODY))
                .andExpect(status().isCreated())
                .andExpect(header().string("Location", containsString("/orders/")))
                .andExpect(jsonPath("$.status").value("PLACED"))
                .andExpect(jsonPath("$.currency").value("EUR"))
                .andExpect(jsonPath("$.total").value(20.48))
                .andExpect(jsonPath("$.lines", hasSize(2)))
                .andExpect(jsonPath("$.lines[0].lineTotal").value(19.98))
                .andExpect(jsonPath("$.version").value(0))
                .andReturn();
        UUID id = UUID.fromString(json.readTree(result.getResponse().getContentAsString()).get("id").asText());

        List<OutboxEvent> events = outbox.findByAggregateIdOrderByIdAsc(id);
        assertThat(events).singleElement().satisfies(e -> {
            assertThat(e.getEventType()).isEqualTo(EventType.ORDER_PLACED);
            assertThat(e.getSentAt()).isNull();
        });
        JsonNode payload = json.readTree(events.get(0).getPayload());
        assertThat(payload.get("eventId").asText()).isEqualTo(events.get(0).getEventId().toString());
        assertThat(payload.get("orderId").asText()).isEqualTo(id.toString());
        assertThat(payload.get("orderVersion").asLong()).isZero();
        assertThat(payload.get("total").decimalValue()).isEqualByComparingTo("20.48");
        assertThat(payload.get("lines")).hasSize(2);

        mvc.perform(get("/orders/{id}", id)).andExpect(status().isOk()).andExpect(jsonPath("$.customerId").value("cust-1"));
    }

    @Test
    void sameIdempotencyKeyAndBodyReturnsTheOriginalOrder() throws Exception {
        JsonNode first = place(BODY, "key-1", 201);
        // Same request with prices written differently: still the same request.
        String retry = BODY.replace("0.5}", "0.50}");
        mvc.perform(post("/orders").contentType(MediaType.APPLICATION_JSON).content(retry)
                        .header(OrderController.IDEMPOTENCY_KEY, "key-1"))
                .andExpect(status().isOk())
                .andExpect(header().string(OrderController.REPLAYED, "true"))
                .andExpect(jsonPath("$.id").value(first.get("id").asText()));
        assertThat(jdbc.queryForObject("select count(*) from orders", Integer.class)).isEqualTo(1);
        assertThat(outbox.count()).isEqualTo(1);
    }

    @Test
    void sameIdempotencyKeyWithADifferentBodyIs422() throws Exception {
        place(BODY, "key-2", 201);
        JsonNode problem = place(BODY.replace("\"quantity\":2", "\"quantity\":3"), "key-2", 422);
        assertThat(problem.get("type").asText()).endsWith("#idempotency-key-reused");
        assertThat(jdbc.queryForObject("select count(*) from orders", Integer.class)).isEqualTo(1);
    }

    @Test
    void concurrentRequestsWithOneKeyCreateOneOrder() throws Exception {
        ExecutorService pool = Executors.newFixedThreadPool(4);
        try {
            Callable<Integer> call = () -> mvc.perform(post("/orders").contentType(MediaType.APPLICATION_JSON)
                    .content(BODY).header(OrderController.IDEMPOTENCY_KEY, "key-race"))
                    .andReturn().getResponse().getStatus();
            List<Future<Integer>> results = pool.invokeAll(List.of(call, call, call, call));
            List<Integer> statuses = results.stream().map(f -> {
                try {
                    return f.get();
                } catch (Exception e) {
                    throw new IllegalStateException(e);
                }
            }).toList();
            assertThat(statuses).containsOnly(200, 201);
            assertThat(statuses).containsOnlyOnce(201);
        } finally {
            pool.shutdownNow();
        }
        assertThat(jdbc.queryForObject("select count(*) from orders", Integer.class)).isEqualTo(1);
        assertThat(outbox.count()).isEqualTo(1);
    }

    @Test
    void invalidBodyListsFieldErrors() throws Exception {
        JsonNode problem = place("""
                {"customerId":"","currency":"EURO","lines":[{"sku":"A","quantity":0,"unitPrice":1.001}]}""", null, 400);
        assertThat(problem.get("type").asText()).endsWith("#validation");
        JsonNode errors = problem.get("errors");
        assertThat(errors.has("customerId")).isTrue();
        assertThat(errors.get("currency").asText()).contains("ISO 4217");
        assertThat(errors.has("lines[0].quantity")).isTrue();
        assertThat(errors.has("lines[0].unitPrice")).isTrue();

        JsonNode empty = place("{\"customerId\":\"c\",\"currency\":\"EUR\",\"lines\":[]}", null, 400);
        assertThat(empty.get("errors").has("lines")).as(empty.toString()).isTrue();
        assertThat(outbox.count()).isZero();
    }

    @Test
    void badIdempotencyKeyIs400() throws Exception {
        JsonNode problem = place(BODY, "has space", 400);
        assertThat(problem.get("errors").has(OrderController.IDEMPOTENCY_KEY)).isTrue();
    }

    @Test
    void unknownOrderIs404AndBadIdIs400() throws Exception {
        mvc.perform(get("/orders/{id}", UUID.randomUUID()))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.type", containsString("#not-found")));
        mvc.perform(get("/orders/not-a-uuid")).andExpect(status().isBadRequest());
    }

    @Test
    void cancelWritesAnEventAndASecondCancelIs409() throws Exception {
        String id = place(BODY, null, 201).get("id").asText();
        mvc.perform(post("/orders/{id}/cancel", id).contentType(MediaType.APPLICATION_JSON)
                        .content("{\"reason\":\"changed my mind\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("CANCELLED"))
                .andExpect(jsonPath("$.cancelReason").value("changed my mind"))
                .andExpect(jsonPath("$.version").value(1));

        List<OutboxEvent> events = outbox.findByAggregateIdOrderByIdAsc(UUID.fromString(id));
        assertThat(events).extracting(OutboxEvent::getEventType)
                .containsExactly(EventType.ORDER_PLACED, EventType.ORDER_CANCELLED);
        JsonNode cancelled = json.readTree(events.get(1).getPayload());
        assertThat(cancelled.get("orderVersion").asLong()).isEqualTo(1);
        assertThat(cancelled.get("status").asText()).isEqualTo("CANCELLED");

        mvc.perform(post("/orders/{id}/cancel", id))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.currentStatus").value("CANCELLED"));
        assertThat(outbox.count()).isEqualTo(2);
    }

    @Test
    void listFiltersByStatusNewestFirst() throws Exception {
        String a = place(BODY, null, 201).get("id").asText();
        String b = place(BODY, null, 201).get("id").asText();
        mvc.perform(post("/orders/{id}/cancel", a)).andExpect(status().isOk());

        mvc.perform(get("/orders").param("status", "PLACED"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items", hasSize(1)))
                .andExpect(jsonPath("$.items[0].id").value(b))
                .andExpect(jsonPath("$.totalItems").value(1));
        mvc.perform(get("/orders").param("size", "1"))
                .andExpect(jsonPath("$.items", hasSize(1)))
                .andExpect(jsonPath("$.totalPages").value(2));
        mvc.perform(get("/orders").param("size", "500")).andExpect(status().isBadRequest());
        mvc.perform(get("/orders").param("status", "SHIPPED")).andExpect(status().isBadRequest());
    }

    @Test
    void adminEndpointsDoNotExistWithoutAToken() throws Exception {
        mvc.perform(get("/admin/dlt")).andExpect(status().isNotFound());
        mvc.perform(post("/admin/dlt/replay").contentType(MediaType.APPLICATION_JSON)
                .content("{\"partition\":0,\"offset\":0}")).andExpect(status().isNotFound());
    }

    @Test
    void customerOrdersComeFromTheProjectionAndValidateTheLimit() throws Exception {
        mvc.perform(get("/customers/nobody/orders"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.customerId").value("nobody"))
                .andExpect(jsonPath("$.orders", hasSize(0)));
        mvc.perform(get("/customers/nobody/orders").param("limit", "0")).andExpect(status().isBadRequest());
        mvc.perform(get("/customers/" + "c".repeat(65) + "/orders")).andExpect(status().isBadRequest());
    }
}
