package com.kotesh.orders.projection;

import static org.assertj.core.api.Assertions.assertThat;

import com.kotesh.orders.metrics.OrdersMetrics;
import com.kotesh.orders.outbox.EventType;
import com.kotesh.orders.outbox.OrderEvent;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.math.BigDecimal;
import java.time.Clock;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.orm.jpa.DataJpaTest;
import org.springframework.boot.test.autoconfigure.orm.jpa.TestEntityManager;

@DataJpaTest
class OrderProjectorTest {

    private static final Instant T0 = Instant.parse("2026-12-27T10:00:00Z");

    @Autowired
    OrderSummaryRepository summaries;

    @Autowired
    TestEntityManager em;

    private final SimpleMeterRegistry registry = new SimpleMeterRegistry();

    private OrderProjector projector() {
        return new OrderProjector(summaries, new OrdersMetrics(registry), Clock.fixed(T0.plusSeconds(60), ZoneOffset.UTC));
    }

    private static OrderEvent snapshot(UUID orderId, EventType type, long version, String status) {
        return new OrderEvent(UUID.randomUUID(), type, orderId, version, "cust-p", status, "EUR",
                new BigDecimal("12.50"), List.of(new OrderEvent.Line("SKU-1", 1, new BigDecimal("12.50"))),
                null, T0.plusSeconds(version));
    }

    private OrderSummary stored(UUID orderId) {
        em.flush();
        em.clear();
        return summaries.findById(orderId).orElseThrow();
    }

    private double count(String result) {
        var counter = registry.find("orders.projection.snapshots").tag("result", result).counter();
        return counter == null ? 0 : counter.count();
    }

    @Test
    void theFirstSnapshotCreatesTheRowAndNewerOnesReplaceIt() {
        UUID id = UUID.randomUUID();
        OrderProjector projector = projector();

        assertThat(projector.apply(snapshot(id, EventType.ORDER_PLACED, 0, "PLACED"))).isEqualTo(OrderProjector.Result.APPLIED);
        OrderEvent confirmed = snapshot(id, EventType.ORDER_CONFIRMED, 1, "CONFIRMED");
        assertThat(projector.apply(confirmed)).isEqualTo(OrderProjector.Result.APPLIED);

        OrderSummary s = stored(id);
        assertThat(s.getStatus()).isEqualTo("CONFIRMED");
        assertThat(s.getOrderVersion()).isEqualTo(1);
        assertThat(s.getLastEventId()).isEqualTo(confirmed.eventId());
        assertThat(s.getTotal()).isEqualByComparingTo("12.50");
        assertThat(s.getLineCount()).isEqualTo(1);
        assertThat(s.getOccurredAt()).isEqualTo(T0.plusSeconds(1));
        assertThat(count("APPLIED")).isEqualTo(2);
    }

    @Test
    void aLateOlderSnapshotIsDropped() {
        UUID id = UUID.randomUUID();
        OrderProjector projector = projector();

        projector.apply(snapshot(id, EventType.ORDER_CANCELLED, 2, "CANCELLED"));
        assertThat(projector.apply(snapshot(id, EventType.ORDER_CONFIRMED, 1, "CONFIRMED")))
                .isEqualTo(OrderProjector.Result.STALE);
        assertThat(projector.apply(snapshot(id, EventType.ORDER_PLACED, 0, "PLACED")))
                .isEqualTo(OrderProjector.Result.STALE);

        OrderSummary s = stored(id);
        assertThat(s.getStatus()).isEqualTo("CANCELLED");
        assertThat(s.getOrderVersion()).isEqualTo(2);
        assertThat(count("STALE")).isEqualTo(2);
    }

    @Test
    void aRedeliveredSnapshotOfTheSameVersionIsDropped() {
        UUID id = UUID.randomUUID();
        OrderProjector projector = projector();
        OrderEvent placed = snapshot(id, EventType.ORDER_PLACED, 0, "PLACED");

        projector.apply(placed);
        assertThat(projector.apply(placed)).isEqualTo(OrderProjector.Result.STALE);
        assertThat(stored(id).getLastEventId()).isEqualTo(placed.eventId());
    }

    @Test
    void summariesAreListedNewestFirstWithCountsPerStatus() {
        OrderProjector projector = projector();
        UUID a = UUID.randomUUID();
        UUID b = UUID.randomUUID();
        UUID c = UUID.randomUUID();
        projector.apply(snapshot(a, EventType.ORDER_PLACED, 0, "PLACED"));
        projector.apply(snapshot(b, EventType.ORDER_CONFIRMED, 1, "CONFIRMED"));
        projector.apply(snapshot(c, EventType.ORDER_CONFIRMED, 2, "CONFIRMED"));
        em.flush();

        assertThat(summaries.findByCustomerIdOrderByOccurredAtDesc("cust-p", org.springframework.data.domain.PageRequest.of(0, 10)))
                .extracting(OrderSummary::getOrderId).containsExactly(c, b, a);
        assertThat(summaries.countByStatus("cust-p"))
                .extracting(OrderSummaryRepository.StatusCount::getStatus, OrderSummaryRepository.StatusCount::getOrders)
                .containsExactlyInAnyOrder(org.assertj.core.groups.Tuple.tuple("PLACED", 1L),
                        org.assertj.core.groups.Tuple.tuple("CONFIRMED", 2L));
        assertThat(summaries.countByStatus("nobody")).isEmpty();
    }
}
