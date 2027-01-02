package com.kotesh.supportbot.board;

import com.fasterxml.jackson.annotation.JsonFormat;
import java.time.Instant;
import java.time.LocalDate;
import java.util.List;

/**
 * The task board's REST API (springboot-angular-tasks, {@code /api/tasks}) as the bot uses it.
 * Implementations: {@link RestTaskBoard} over HTTP and {@link InMemoryTaskBoard} for tests and
 * demos.
 */
public interface TaskBoard {

    enum Status { TODO, IN_PROGRESS, DONE }

    enum Priority { LOW, MEDIUM, HIGH }

    /** A task as the API returns it; {@code overdue} is worked out by the board. */
    record Task(long id, String title, String description, Status status, Priority priority, LocalDate dueDate,
                boolean overdue, Instant createdAt, Instant updatedAt) {
    }

    /**
     * The body of {@code POST /api/tasks}; a null priority becomes MEDIUM on the board. The due
     * date is always written as {@code yyyy-MM-dd}, whatever the ObjectMapper's date settings.
     */
    record NewTask(String title, String description, Priority priority,
                   @JsonFormat(shape = JsonFormat.Shape.STRING, pattern = "yyyy-MM-dd") LocalDate dueDate) {
    }

    /** {@code GET /api/tasks?status=&overdue=}; a null status means every column. */
    List<Task> list(Status status, boolean overdueOnly);

    /** @throws TaskNotFoundException when there is no task with this id */
    Task get(long id);

    Task create(NewTask task);

    /** {@code PATCH /api/tasks/{id}/status}. @throws TaskNotFoundException */
    Task move(long id, Status status);

    /** @throws TaskNotFoundException */
    void delete(long id);

    /** The board answered 404 for a task id. */
    class TaskNotFoundException extends RuntimeException {
        private final long id;

        public TaskNotFoundException(long id) {
            super("There is no task " + id + " on the board.");
            this.id = id;
        }

        public long id() {
            return id;
        }
    }

    /** The board refused the request (validation) or couldn't be reached. */
    class TaskBoardException extends RuntimeException {
        public TaskBoardException(String message, Throwable cause) {
            super(message, cause);
        }
    }
}
