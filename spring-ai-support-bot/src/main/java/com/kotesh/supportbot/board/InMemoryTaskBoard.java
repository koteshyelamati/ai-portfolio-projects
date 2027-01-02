package com.kotesh.supportbot.board;

import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicLong;

/**
 * A board kept in memory with the same rules as springboot-angular-tasks: new tasks start in
 * TODO with MEDIUM priority unless told otherwise, a task is overdue when its due date is
 * before today (the clock's date) and it isn't DONE, and lists are sorted by id.
 */
public class InMemoryTaskBoard implements TaskBoard {

    static final int MAX_TITLE = 120;
    static final int MAX_DESCRIPTION = 2000;

    private record Stored(long id, String title, String description, Status status, Priority priority,
                          LocalDate dueDate, Instant createdAt, Instant updatedAt) {
    }

    private final Map<Long, Stored> tasks = new ConcurrentHashMap<>();
    private final AtomicLong ids = new AtomicLong();
    private final Clock clock;

    public InMemoryTaskBoard(Clock clock) {
        this.clock = clock;
    }

    @Override
    public List<Task> list(Status status, boolean overdueOnly) {
        return tasks.values().stream()
                .sorted(Comparator.comparingLong(Stored::id))
                .map(this::view)
                .filter(t -> status == null || t.status() == status)
                .filter(t -> !overdueOnly || t.overdue())
                .toList();
    }

    @Override
    public Task get(long id) {
        return view(find(id));
    }

    @Override
    public Task create(NewTask task) {
        Objects.requireNonNull(task, "task");
        if (task.title() == null || task.title().isBlank()) {
            throw new TaskBoardException("title: must not be blank", null);
        }
        if (task.title().length() > MAX_TITLE) {
            throw new TaskBoardException("title: size must be between 0 and " + MAX_TITLE, null);
        }
        if (task.description() != null && task.description().length() > MAX_DESCRIPTION) {
            throw new TaskBoardException("description: size must be between 0 and " + MAX_DESCRIPTION, null);
        }
        Instant now = clock.instant();
        var stored = new Stored(ids.incrementAndGet(), task.title().strip(), task.description(), Status.TODO,
                task.priority() == null ? Priority.MEDIUM : task.priority(), task.dueDate(), now, now);
        tasks.put(stored.id(), stored);
        return view(stored);
    }

    @Override
    public Task move(long id, Status status) {
        Objects.requireNonNull(status, "status");
        Stored moved = tasks.computeIfPresent(id, (k, t) -> new Stored(t.id(), t.title(), t.description(), status,
                t.priority(), t.dueDate(), t.createdAt(), clock.instant()));
        if (moved == null) {
            throw new TaskNotFoundException(id);
        }
        return view(moved);
    }

    @Override
    public void delete(long id) {
        if (tasks.remove(id) == null) {
            throw new TaskNotFoundException(id);
        }
    }

    /** Removes every task and restarts ids at 1. */
    public void clear() {
        tasks.clear();
        ids.set(0);
    }

    private Stored find(long id) {
        Stored t = tasks.get(id);
        if (t == null) {
            throw new TaskNotFoundException(id);
        }
        return t;
    }

    private Task view(Stored t) {
        LocalDate today = LocalDate.now(clock);
        boolean overdue = t.dueDate() != null && t.dueDate().isBefore(today) && t.status() != Status.DONE;
        return new Task(t.id(), t.title(), t.description(), t.status(), t.priority(), t.dueDate(), overdue,
                t.createdAt(), t.updatedAt());
    }
}
