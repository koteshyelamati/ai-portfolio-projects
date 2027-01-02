package com.kotesh.supportbot.board;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;

class PendingActionsTest {

    /** A clock the test moves forward. */
    static final class MutableClock extends Clock {
        Instant now = Instant.parse("2027-01-02T10:00:00Z");

        @Override
        public ZoneId getZone() {
            return ZoneOffset.UTC;
        }

        @Override
        public Clock withZone(ZoneId zone) {
            return this;
        }

        @Override
        public Instant instant() {
            return now;
        }
    }

    final MutableClock clock = new MutableClock();
    final PendingActions actions = new PendingActions(clock, Duration.ofMinutes(15));

    @Test
    void anActionCanBeTakenOnce() {
        var action = actions.requestDelete(4, "Old report");
        assertThat(action.tool()).isEqualTo("delete_task");
        assertThat(action.expiresAt()).isEqualTo(clock.now.plus(Duration.ofMinutes(15)));
        assertThat(actions.take(action.id())).contains(action);
        assertThat(actions.take(action.id())).isEmpty();
    }

    @Test
    void unknownIdsAreEmpty() {
        assertThat(actions.take("nope")).isEmpty();
    }

    @Test
    void expiredActionsCantBeTaken() {
        var action = actions.requestDelete(4, "Old report");
        clock.now = clock.now.plus(Duration.ofMinutes(15));
        assertThat(actions.take(action.id())).isEmpty();
    }

    @Test
    void expiredActionsAreSwept() {
        actions.requestDelete(1, "a");
        clock.now = clock.now.plus(Duration.ofMinutes(10));
        actions.requestDelete(2, "b");
        assertThat(actions.size()).isEqualTo(2);
        clock.now = clock.now.plus(Duration.ofMinutes(6));
        assertThat(actions.size()).isEqualTo(1);
    }

    @Test
    void concurrentTakesRunTheActionOnce() throws Exception {
        var action = actions.requestDelete(4, "Old report");
        var wins = new AtomicInteger();
        List<Callable<Void>> takes = new ArrayList<>();
        for (int i = 0; i < 8; i++) {
            takes.add(() -> {
                actions.take(action.id()).ifPresent(a -> wins.incrementAndGet());
                return null;
            });
        }
        try (var pool = Executors.newFixedThreadPool(8)) {
            pool.invokeAll(takes);
        }
        assertThat(wins).hasValue(1);
    }

    @Test
    void theTtlMustBePositive() {
        assertThatThrownBy(() -> new PendingActions(clock, Duration.ZERO)).isInstanceOf(IllegalArgumentException.class);
    }
}
