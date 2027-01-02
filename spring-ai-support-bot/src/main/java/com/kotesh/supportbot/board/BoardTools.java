package com.kotesh.supportbot.board;

import com.kotesh.supportbot.board.PendingActions.PendingAction;
import com.kotesh.supportbot.board.TaskBoard.NewTask;
import com.kotesh.supportbot.board.TaskBoard.Priority;
import com.kotesh.supportbot.board.TaskBoard.Status;
import com.kotesh.supportbot.board.TaskBoard.Task;
import com.kotesh.supportbot.board.TaskBoard.TaskBoardException;
import com.kotesh.supportbot.board.TaskBoard.TaskNotFoundException;
import java.time.LocalDate;
import java.time.format.DateTimeParseException;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import org.springframework.ai.chat.model.ToolContext;
import org.springframework.ai.tool.annotation.Tool;
import org.springframework.ai.tool.annotation.ToolParam;

/**
 * The board as Spring AI tools. Every tool returns a small JSON object, and a refusal from the
 * board (unknown id, bad status or date, board down) comes back as {@code {"error": "..."}} so
 * the model can tell the user instead of the request failing. {@code delete_task} deletes
 * nothing: it records a {@link PendingAction} and the user confirms it through the API.
 */
public class BoardTools {

    /**
     * A task as the model sees it: no timestamps or description, to keep prompts short. The due
     * date is a yyyy-MM-dd string because Spring AI's tool-result converter writes a
     * {@code LocalDate} as an array ({@code [2027,1,10]}).
     */
    public record TaskView(long id, String title, Status status, Priority priority, String dueDate, boolean overdue) {
        static TaskView of(Task t) {
            return new TaskView(t.id(), t.title(), t.status(), t.priority(),
                    t.dueDate() == null ? null : t.dueDate().toString(), t.overdue());
        }
    }

    public record TaskList(int count, List<TaskView> tasks) {
    }

    public record TaskResult(TaskView task) {
    }

    public record ConfirmationRequired(String status, String actionId, TaskView task, String message) {
    }

    public record ToolError(String error) {
    }

    private final TaskBoard board;
    private final PendingActions pending;

    public BoardTools(TaskBoard board, PendingActions pending) {
        this.board = board;
        this.pending = pending;
    }

    @Tool(name = "list_tasks", description = "List tasks on the board, optionally only one column "
            + "(TODO, IN_PROGRESS or DONE) or only overdue tasks. Sorted by id.")
    public Object listTasks(
            @ToolParam(required = false, description = "TODO, IN_PROGRESS or DONE; leave out for every column") String status,
            @ToolParam(required = false, description = "true for only tasks past their due date that aren't done") Boolean overdueOnly,
            ToolContext context) {
        var args = args("status", status, "overdueOnly", overdueOnly);
        return run("list_tasks", args, context, () -> {
            Status s = status == null || status.isBlank() ? null : parseStatus(status);
            List<TaskView> tasks = board.list(s, Boolean.TRUE.equals(overdueOnly)).stream().map(TaskView::of).toList();
            return new TaskList(tasks.size(), tasks);
        });
    }

    @Tool(name = "get_task", description = "Get one task by its id.")
    public Object getTask(@ToolParam(description = "the task id") long id, ToolContext context) {
        return run("get_task", args("id", id), context, () -> new TaskResult(TaskView.of(board.get(id))));
    }

    @Tool(name = "create_task", description = "Create a task in the TODO column.")
    public Object createTask(
            @ToolParam(description = "the title, at most 120 characters") String title,
            @ToolParam(required = false, description = "LOW, MEDIUM or HIGH; MEDIUM when left out") String priority,
            @ToolParam(required = false, description = "due date as yyyy-MM-dd") String dueDate,
            @ToolParam(required = false, description = "a longer description") String description,
            ToolContext context) {
        var args = args("title", title, "priority", priority, "dueDate", dueDate, "description", description);
        return run("create_task", args, context, () -> {
            Priority p = priority == null || priority.isBlank() ? null : parsePriority(priority);
            LocalDate due = dueDate == null || dueDate.isBlank() ? null : parseDate(dueDate);
            return new TaskResult(TaskView.of(board.create(new NewTask(title, description, p, due))));
        });
    }

    @Tool(name = "move_task", description = "Move a task to another column: TODO, IN_PROGRESS or DONE.")
    public Object moveTask(
            @ToolParam(description = "the task id") long id,
            @ToolParam(description = "TODO, IN_PROGRESS or DONE") String status,
            ToolContext context) {
        return run("move_task", args("id", id, "status", status), context,
                () -> new TaskResult(TaskView.of(board.move(id, parseStatus(status)))));
    }

    @Tool(name = "delete_task", description = "Ask to delete a task. Nothing is deleted until the user "
            + "confirms; tell them the delete is waiting for their confirmation.")
    public Object deleteTask(@ToolParam(description = "the task id") long id, ToolContext context) {
        ActionLog log = ActionLog.from(context);
        return run("delete_task", args("id", id), context, () -> {
            Task task = board.get(id);
            PendingAction action = pending.requestDelete(task.id(), task.title());
            log.pending(action);
            return new ConfirmationRequired("confirmation_required", action.id(), TaskView.of(task),
                    "Deleting task " + task.id() + " can't be undone; it is waiting for the user's confirmation.");
        });
    }

    private interface Call {
        Object run();
    }

    private static Object run(String tool, Map<String, Object> args, ToolContext context, Call call) {
        ActionLog log = ActionLog.from(context);
        try {
            Object result = call.run();
            log.record(tool, args, true, summary(result));
            return result;
        } catch (TaskNotFoundException | TaskBoardException | IllegalArgumentException e) {
            log.record(tool, args, false, e.getMessage());
            return new ToolError(e.getMessage());
        }
    }

    private static String summary(Object result) {
        return switch (result) {
            case TaskList l -> l.count() + (l.count() == 1 ? " task" : " tasks");
            case TaskResult r -> "task " + r.task().id() + " " + r.task().status();
            case ConfirmationRequired c -> "waiting for confirmation";
            default -> "ok";
        };
    }

    /** "done", "In progress", "in-progress" and "IN_PROGRESS" are all fine. */
    static Status parseStatus(String value) {
        String v = normalize(value);
        return switch (v) {
            case "TODO", "TO_DO" -> Status.TODO;
            case "IN_PROGRESS", "DOING", "STARTED" -> Status.IN_PROGRESS;
            case "DONE", "COMPLETE", "COMPLETED", "FINISHED" -> Status.DONE;
            default -> throw new IllegalArgumentException("Unknown status '" + value + "'; use TODO, IN_PROGRESS or DONE.");
        };
    }

    static Priority parsePriority(String value) {
        try {
            return Priority.valueOf(normalize(value));
        } catch (IllegalArgumentException e) {
            throw new IllegalArgumentException("Unknown priority '" + value + "'; use LOW, MEDIUM or HIGH.");
        }
    }

    static LocalDate parseDate(String value) {
        try {
            return LocalDate.parse(value.strip());
        } catch (DateTimeParseException e) {
            throw new IllegalArgumentException("Can't read the date '" + value + "'; use yyyy-MM-dd.");
        }
    }

    private static String normalize(String value) {
        return value.strip().toUpperCase(Locale.ROOT).replaceAll("[\\s-]+", "_");
    }

    /** Arguments in order, leaving out the ones not given. */
    private static Map<String, Object> args(Object... pairs) {
        var map = new LinkedHashMap<String, Object>();
        for (int i = 0; i < pairs.length; i += 2) {
            if (pairs[i + 1] != null) {
                map.put((String) pairs[i], pairs[i + 1]);
            }
        }
        return map;
    }
}
