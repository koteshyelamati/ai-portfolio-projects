package com.kotesh.orders;

import static org.assertj.core.api.Assertions.assertThat;
import static org.awaitility.Awaitility.await;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.doCallRealMethod;
import static org.mockito.Mockito.doThrow;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.kotesh.orders.consumer.PaymentHandler;
import com.kotesh.orders.domain.Order;
import com.kotesh.orders.domain.OrderService;
import com.kotesh.orders.domain.OrderStatus;
import com.kotesh.orders.domain.PlaceOrderCommand;
import com.kotesh.orders.outbox.OrderEvent;
import java.math.BigDecimal;
import java.time.Duration;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.kafka.test.context.EmbeddedKafka;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;
import org.springframework.test.web.servlet.MockMvc;

/**
 * A payment step that keeps failing sends ORDER_PLACED to the DLT; once it works again the
 * operator lists the DLT, replays the record and the order is confirmed. A second replay is 409.
 */
@SpringBootTest(properties = {
    "spring.kafka.bootstrap-servers=${spring.embedded.kafka.brokers}",
    "orders.outbox.poll-interval=100ms",
    "orders.payments.max-retries=1",
    "orders.payments.retry-interval=50ms",
    "orders.admin.token=" + DeadLetterReplayKafkaTest.TOKEN
})
@EmbeddedKafka(partitions = 3, topics = {"orders.events", "orders.events.DLT"})
@AutoConfigureMockMvc
// Each class has its own broker; close the context (and its listeners) when the class is done,
// so a cached context's consumers can't pick up another class's records.
@DirtiesContext
class DeadLetterReplayKafkaTest {

    static final String TOKEN = "replay-test-token-0123456789";
    private static final String AUTH = "Bearer " + TOKEN;
    private static final Duration WAIT = Duration.ofSeconds(30);

    @Autowired
    MockMvc mvc;

    @Autowired
    OrderService service;

    @Autowired
    ObjectMapper json;

    @MockitoSpyBean
    PaymentHandler handler;

    /** The DLT record for an order, searched across all partitions. */
    private JsonNode deadLetterFor(UUID orderId) throws Exception {
        for (int p = 0; p < 3; p++) {
            String body = mvc.perform(get("/admin/dlt").param("partition", String.valueOf(p)).param("limit", "100")
                    .header("Authorization", AUTH)).andExpect(status().isOk()).andReturn().getResponse().getContentAsString();
            for (JsonNode record : json.readTree(body).get("records")) {
                if (orderId.toString().equals(record.get("key").asText())) {
                    return record;
                }
            }
        }
        return null;
    }

    private String replay(JsonNode record) {
        return "{\"partition\":" + record.get("partition").asInt() + ",\"offset\":" + record.get("offset").asLong() + "}";
    }

    @Test
    void aDeadLetteredEventIsReplayedOnceAfterTheFix() throws Exception {
        doThrow(new IllegalStateException("payment provider down")).when(handler).handle(any(OrderEvent.class));

        Order order = service.place(new PlaceOrderCommand("cust-dlt", "EUR",
                List.of(new PlaceOrderCommand.Line("SKU-1", 1, new BigDecimal("5.00")))), null).order();
        await().atMost(WAIT).until(() -> deadLetterFor(order.getId()) != null);

        JsonNode dead = deadLetterFor(order.getId());
        assertThat(dead.get("eventType").asText()).isEqualTo("ORDER_PLACED");
        assertThat(dead.get("originalTopic").asText()).isEqualTo("orders.events");
        assertThat(dead.get("exceptionClass").asText()).isEqualTo("java.lang.IllegalStateException");
        assertThat(dead.get("exceptionMessage").asText()).contains("payment provider down");
        assertThat(dead.get("replayedAt").isNull()).isTrue();
        assertThat(service.get(order.getId()).getStatus()).isEqualTo(OrderStatus.PLACED);

        doCallRealMethod().when(handler).handle(any(OrderEvent.class));
        mvc.perform(post("/admin/dlt/replay").header("Authorization", AUTH)
                        .contentType(MediaType.APPLICATION_JSON).content(replay(dead)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.eventId").value(dead.get("eventId").asText()))
                .andExpect(jsonPath("$.replayedAt").isNotEmpty());

        await().atMost(WAIT).until(() -> service.get(order.getId()).getStatus() == OrderStatus.CONFIRMED);
        assertThat(deadLetterFor(order.getId()).get("replayedAt").isNull()).isFalse();

        mvc.perform(post("/admin/dlt/replay").header("Authorization", AUTH)
                        .contentType(MediaType.APPLICATION_JSON).content(replay(dead)))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.type").value(org.hamcrest.Matchers.endsWith("#already-replayed")))
                .andExpect(jsonPath("$.replayedAt").isNotEmpty());
    }

    @Test
    void unknownPositionsAndBadRequestsAreRejected() throws Exception {
        mvc.perform(post("/admin/dlt/replay").header("Authorization", AUTH)
                        .contentType(MediaType.APPLICATION_JSON).content("{\"partition\":0,\"offset\":999999}"))
                .andExpect(status().isNotFound());
        mvc.perform(post("/admin/dlt/replay").header("Authorization", AUTH)
                        .contentType(MediaType.APPLICATION_JSON).content("{\"partition\":7,\"offset\":0}"))
                .andExpect(status().isBadRequest());
        mvc.perform(post("/admin/dlt/replay").header("Authorization", AUTH)
                        .contentType(MediaType.APPLICATION_JSON).content("{\"offset\":0}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.errors.partition").exists());
        mvc.perform(get("/admin/dlt").param("limit", "500").header("Authorization", AUTH))
                .andExpect(status().isBadRequest());
        mvc.perform(get("/admin/dlt")).andExpect(status().isUnauthorized());
    }
}
