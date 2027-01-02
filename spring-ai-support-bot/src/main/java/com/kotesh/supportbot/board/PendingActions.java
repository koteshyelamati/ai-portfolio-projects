package com.kotesh.supportbot.board;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Deletes waiting for the user's yes. {@code delete_task} only records one here; the delete
 * happens when the user confirms it by id, and at most once: {@link #take} removes the action,
 * so two confirms racing for the same id can't both run it. Actions older than the TTL are
 * dropped and can't be confirmed.
 */
public class PendingActions {

    /** A delete of {@code taskId} waiting for a yes. */
    public record PendingAction(String id, String tool, long taskId, String title, Instant expiresAt) {
    }

    private final Map<String, PendingAction> actions = new ConcurrentHashMap<>();
    private final Clock clock;
    private final Duration ttl;

    public PendingActions(Clock clock, Duration ttl) {
        if (ttl.isNegative() || ttl.isZero()) {
            throw new IllegalArgumentException("ttl must be positive");
        }
        this.clock = clock;
        this.ttl = ttl;
    }

    public PendingAction requestDelete(long taskId, String title) {
        sweep();
        var action = new PendingAction(UUID.randomUUID().toString(), "delete_task", taskId, title, clock.instant().plus(ttl));
        actions.put(action.id(), action);
        return action;
    }

    /** Removes and returns the action if it exists and hasn't expired. */
    public Optional<PendingAction> take(String id) {
        PendingAction action = actions.remove(id);
        if (action == null || expired(action)) {
            return Optional.empty();
        }
        return Optional.of(action);
    }

    public int size() {
        sweep();
        return actions.size();
    }

    private void sweep() {
        actions.values().removeIf(this::expired);
    }

    private boolean expired(PendingAction action) {
        return !clock.instant().isBefore(action.expiresAt());
    }
}
