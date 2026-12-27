package com.kotesh.orders;

import static org.assertj.core.api.Assertions.assertThat;
import static org.awaitility.Awaitility.await;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.kotesh.orders.consumer.ProcessedEventRepository;
import com.kotesh.orders.domain.Order;
import com.kotesh.orders.domain.OrderService;
import com.kotesh.orders.domain.OrderStatus;
import com.kotesh.orders.domain.PlaceOrderCommand;
import com.kotesh.orders.outbox.OrderEvent;
import com.kotesh.orders.outbox.OutboxRelay;
import com.kotesh.orders.outbox.OutboxRepository;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;
import org.apache.kafka.clients.admin.AdminClient;
import org.apache.kafka.clients.admin.OffsetSpec;
import org.apache.kafka.clients.consumer.Consumer;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.clients.consumer.OffsetAndMetadata;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.actuate.observability.AutoConfigureObservability;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.kafka.core.DefaultKafkaConsumerFactory;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.kafka.test.EmbeddedKafkaBroker;
import org.springframework.kafka.test.context.EmbeddedKafka;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.kafka.test.utils.KafkaTestUtils;

/**
 * The whole flow against an in-process Kafka broker: REST-free order placement → outbox →
 * relay → topic → payment consumer → order confirmed → ORDER_CONFIRMED on the topic.
 */
@SpringBootTest(properties = {
    "spring.kafka.bootstrap-servers=${spring.embedded.kafka.brokers}",
    "orders.outbox.poll-interval=100ms",
    "orders.payments.decline-above=100.00",
    "orders.payments.max-retries=1",
    "orders.payments.retry-interval=50ms"
})
@EmbeddedKafka(partitions = 3, topics = {"orders.events", "orders.events.DLT"})
@AutoConfigureMockMvc
@AutoConfigureObservability(tracing = false)
// Each class has its own broker; close the context (and its listeners) when the class is done,
// so a cached context's consumers can't pick up another class's records.
@DirtiesContext
class OrderFlowKafkaTest {

    private static final Duration WAIT = Duration.ofSeconds(30);

    @Autowired
    OrderService service;

    @Autowired
    OutboxRepository outbox;

    @Autowired
    ProcessedEventRepository processed;

    @Autowired
    KafkaTemplate<String, String> template;

    @Autowired
    EmbeddedKafkaBroker broker;

    @Autowired
    ObjectMapper json;

    @Autowired
    MockMvc mvc;

    private Consumer<String, String> reader;
    private final List<ConsumerRecord<String, String>> seen = new ArrayList<>();

    @BeforeEach
    void openReader() {
        Map<String, Object> props = KafkaTestUtils.consumerProps("test-reader-" + System.nanoTime(), "false", broker);
        props.put("auto.offset.reset", "earliest");
        reader = new DefaultKafkaConsumerFactory<>(props, new StringDeserializer(), new StringDeserializer()).createConsumer();
        reader.subscribe(List.of("orders.events", "orders.events.DLT"));
    }

    @AfterEach
    void closeReader() {
        reader.close();
    }

    private List<ConsumerRecord<String, String>> records(String topic, String key) {
        reader.poll(Duration.ofMillis(200)).forEach(seen::add);
        return seen.stream().filter(r -> r.topic().equals(topic) && key.equals(r.key())).toList();
    }

    private static String header(ConsumerRecord<String, String> record, String name) {
        var h = record.headers().lastHeader(name);
        return h == null ? null : new String(h.value(), StandardCharsets.UTF_8);
    }

    private Order place(String unitPrice) {
        return service.place(new PlaceOrderCommand("cust-it", "EUR",
                List.of(new PlaceOrderCommand.Line("SKU-1", 1, new BigDecimal(unitPrice)))), null).order();
    }

    /** Waits until the payments group has committed every record currently on the topic. */
    private void awaitPaymentsCaughtUp() {
        try (AdminClient admin = AdminClient.create(Map.of("bootstrap.servers", broker.getBrokersAsString()))) {
            await().atMost(WAIT).untilAsserted(() -> {
                Map<TopicPartition, OffsetAndMetadata> committed = admin
                        .listConsumerGroupOffsets("orders-payments").partitionsToOffsetAndMetadata().get();
                var partitions = java.util.stream.IntStream.range(0, 3)
                        .mapToObj(p -> new TopicPartition("orders.events", p))
                        .collect(Collectors.toMap(tp -> tp, tp -> OffsetSpec.latest()));
                var ends = admin.listOffsets(partitions).all().get();
                ends.forEach((tp, end) -> {
                    long done = committed.containsKey(tp) ? committed.get(tp).offset() : 0;
                    assertThat(done).as("committed offset of %s", tp).isEqualTo(end.offset());
                });
            });
        }
    }

    @Test
    void aPlacedOrderIsPublishedPaidAndTheConfirmationPublished() throws Exception {
        Order order = place("25.00");
        String key = order.getId().toString();

        await().atMost(WAIT).until(() -> service.get(order.getId()).getStatus() == OrderStatus.CONFIRMED);
        await().atMost(WAIT).until(() -> outbox.findByAggregateIdOrderByIdAsc(order.getId()).stream()
                .allMatch(e -> e.getSentAt() != null));
        await().atMost(WAIT).until(() -> records("orders.events", key).size() == 2);

        List<ConsumerRecord<String, String>> events = records("orders.events", key);
        assertThat(events).extracting(r -> header(r, OutboxRelay.HEADER_EVENT_TYPE))
                .containsExactly("ORDER_PLACED", "ORDER_CONFIRMED");
        assertThat(events.get(0).partition()).as("one key, one partition").isEqualTo(events.get(1).partition());
        OrderEvent confirmed = json.readValue(events.get(1).value(), OrderEvent.class);
        assertThat(confirmed.orderVersion()).isEqualTo(1);
        assertThat(header(events.get(1), OutboxRelay.HEADER_EVENT_ID)).isEqualTo(confirmed.eventId().toString());
    }

    @Test
    void anOrderAboveTheLimitIsDeclined() {
        Order order = place("500.00");
        await().atMost(WAIT).until(() -> service.get(order.getId()).getStatus() == OrderStatus.CANCELLED);
        assertThat(service.get(order.getId()).getCancelReason()).isEqualTo("payment declined");
        await().atMost(WAIT).until(() -> records("orders.events", order.getId().toString()).size() == 2);
    }

    @Test
    void aDuplicateDeliveryIsHandledOnce() throws Exception {
        Order order = place("10.00");
        String key = order.getId().toString();
        await().atMost(WAIT).until(() -> records("orders.events", key).size() == 2);
        ConsumerRecord<String, String> placed = records("orders.events", key).get(0);
        long processedBefore = processed.count();

        // Redeliver the ORDER_PLACED record, as a relay crash after the ack would.
        template.send("orders.events", key, placed.value()).get();
        awaitPaymentsCaughtUp();

        Order after = service.get(order.getId());
        assertThat(after.getStatus()).isEqualTo(OrderStatus.CONFIRMED);
        assertThat(after.getVersion()).isEqualTo(1);
        assertThat(outbox.findByAggregateIdOrderByIdAsc(order.getId())).hasSize(2);
        assertThat(processed.count()).isEqualTo(processedBefore);
    }

    @Test
    void aPoisonRecordGoesToTheDeadLetterTopicAndTheConsumerKeepsGoing() {
        template.send("orders.events", "poison-1", "{not json");
        await().atMost(WAIT).until(() -> !records("orders.events.DLT", "poison-1").isEmpty());

        ConsumerRecord<String, String> dead = records("orders.events.DLT", "poison-1").get(0);
        assertThat(dead.value()).isEqualTo("{not json");
        assertThat(header(dead, "kafka_dlt-exception-cause-fqcn"))
                .isEqualTo("com.kotesh.orders.consumer.InvalidEventException");
        assertThat(header(dead, "kafka_dlt-original-topic")).isEqualTo("orders.events");

        Order next = place("12.00");
        await().atMost(WAIT).until(() -> service.get(next.getId()).getStatus() == OrderStatus.CONFIRMED);
    }

    private String scrape() throws Exception {
        return mvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get("/actuator/prometheus"))
                .andReturn().getResponse().getContentAsString();
    }

    @Test
    void prometheusShowsRelayPaymentAndDeadLetterMeters() throws Exception {
        Order order = place("7.00");
        await().atMost(WAIT).until(() -> service.get(order.getId()).getStatus() == OrderStatus.CONFIRMED);
        template.send("orders.events", "poison-metrics", "[]");
        await().atMost(WAIT).until(() -> !records("orders.events.DLT", "poison-metrics").isEmpty());

        await().atMost(WAIT).untilAsserted(() -> assertThat(scrape())
                .contains("orders_outbox_sent_total{type=\"ORDER_PLACED\"}")
                .contains("orders_payments_total{outcome=\"CONFIRMED\"}")
                .contains("orders_dlt_published_total{exception=\"InvalidEventException\"}")
                .contains("orders_outbox_unsent ")
                .contains("orders_outbox_oldest_unsent_age_seconds "));
    }

    @Test
    void theProjectionShowsTheCustomersOrderAtItsLatestVersion() throws Exception {
        Order order = service.place(new PlaceOrderCommand("cust-projection", "EUR",
                List.of(new PlaceOrderCommand.Line("SKU-9", 2, new BigDecimal("3.00")))), null).order();
        await().atMost(WAIT).until(() -> service.get(order.getId()).getStatus() == OrderStatus.CONFIRMED);

        await().atMost(WAIT).untilAsserted(() -> {
            String body = mvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders
                    .get("/customers/cust-projection/orders")).andReturn().getResponse().getContentAsString();
            var tree = json.readTree(body);
            assertThat(tree.at("/countsByStatus/CONFIRMED").asLong()).isEqualTo(1);
            assertThat(tree.at("/orders/0/orderId").asText()).isEqualTo(order.getId().toString());
            assertThat(tree.at("/orders/0/orderVersion").asLong()).isEqualTo(1);
            assertThat(tree.at("/orders/0/total").decimalValue()).isEqualByComparingTo("6.00");
        });
    }
}
