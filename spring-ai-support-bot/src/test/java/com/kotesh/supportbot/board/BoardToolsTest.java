package com.kotesh.supportbot.board;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.kotesh.supportbot.board.BoardTools.ConfirmationRequired;
import com.kotesh.supportbot.board.BoardTools.TaskList;
import com.kotesh.supportbot.board.BoardTools.TaskResult;
import com.kotesh.supportbot.board.BoardTools.ToolError;
import com.kotesh.supportbot.board.TaskBoard.NewTask;
import com.kotesh.supportbot.board.TaskBoard.Priority;
import com.kotesh.supportbot.board.TaskBoard.Status;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.Arrays;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.ai.chat.model.ToolContext;
import org.springframework.ai.support.ToolCallbacks;
import org.springframework.ai.tool.ToolCallback;

class BoardToolsTest {

    static final Clock CLOCK = Clock.fixed(Instant.parse("2027-01-02T10:00:00Z"), ZoneOffset.UTC);
    final InMemoryTaskBoard board = new InMemoryTaskBoard(CLOCK);
    final PendingActions pending = new PendingActions(CLOCK, Duration.ofMinutes(15));
    final BoardTools tools = new BoardTools(board, pending);
    final ActionLog log = new ActionLog();
    final ToolContext context = new ToolContext(log.asToolContext());

    @Test
    void listsWithFiltersAndLogsTheCall() {
        board.create(new NewTask("late", null, null, LocalDate.of(2026, 12, 30)));
        board.create(new NewTask("later", null, null, LocalDate.of(2027, 2, 1)));

        var all = (TaskList) tools.listTasks(null, null, context);
        assertThat(all.count()).isEqualTo(2);
        var overdue = (TaskList) tools.listTasks("todo", true, context);
        assertThat(overdue.tasks()).extracting(BoardTools.TaskView::title).containsExactly("late");

        assertThat(log.entries()).hasSize(2);
        assertThat(log.entries().get(1).arguments()).containsEntry("status", "todo").containsEntry("overdueOnly", true);
        assertThat(log.entries().get(1).result()).isEqualTo("1 task");
    }

    @Test
    void createsWithPriorityAndDueDate() {
        var created = (TaskResult) tools.createTask("Write notes", "high", "2027-01-10", null, context);
        assertThat(created.task().priority()).isEqualTo(Priority.HIGH);
        assertThat(created.task().dueDate()).isEqualTo("2027-01-10");
        assertThat(created.task().status()).isEqualTo(Status.TODO);
        assertThat(log.entries().getFirst().arguments()).containsOnlyKeys("title", "priority", "dueDate");
    }

    @Test
    void movesWithLooseStatusNames() {
        long id = board.create(new NewTask("a", null, null, null)).id();
        assertThat(((TaskResult) tools.moveTask(id, "in progress", context)).task().status()).isEqualTo(Status.IN_PROGRESS);
        assertThat(((TaskResult) tools.moveTask(id, "Done", context)).task().status()).isEqualTo(Status.DONE);
    }

    @Test
    void refusalsComeBackAsErrors() {
        assertThat(tools.getTask(9, context)).isEqualTo(new ToolError("There is no task 9 on the board."));
        assertThat(tools.moveTask(9, "done", context)).isInstanceOf(ToolError.class);
        long id = board.create(new NewTask("a", null, null, null)).id();
        assertThat(((ToolError) tools.moveTask(id, "blocked", context)).error()).contains("Unknown status 'blocked'");
        assertThat(((ToolError) tools.createTask("b", "urgent", null, null, context)).error()).contains("Unknown priority");
        assertThat(((ToolError) tools.createTask("b", null, "next friday", null, context)).error()).contains("yyyy-MM-dd");
        assertThat(((ToolError) tools.createTask(" ", null, null, null, context)).error()).isEqualTo("title: must not be blank");
        assertThat(log.entries()).filteredOn(e -> !e.ok()).hasSize(6);
        assertThat(board.list(null, false)).hasSize(1);
    }

    @Test
    void deleteOnlyAsksForConfirmation() {
        long id = board.create(new NewTask("Old report", null, null, null)).id();
        var result = (ConfirmationRequired) tools.deleteTask(id, context);
        assertThat(result.status()).isEqualTo("confirmation_required");
        assertThat(result.task().title()).isEqualTo("Old report");
        assertThat(board.list(null, false)).hasSize(1);
        assertThat(log.pending()).isNotNull();
        assertThat(log.pending().id()).isEqualTo(result.actionId());
        assertThat(pending.take(result.actionId())).get().extracting(PendingActions.PendingAction::taskId).isEqualTo(id);
    }

    @Test
    void deletingAnUnknownTaskAsksNothing() {
        assertThat(tools.deleteTask(5, context)).isInstanceOf(ToolError.class);
        assertThat(log.pending()).isNull();
        assertThat(pending.size()).isZero();
    }

    @Test
    void worksWithoutALogInTheContext() {
        assertThat(tools.listTasks(null, null, new ToolContext(java.util.Map.of()))).isInstanceOf(TaskList.class);
    }

    @Test
    void springAiSeesFiveToolsWithSchemas() {
        List<ToolCallback> callbacks = Arrays.asList(ToolCallbacks.from(tools));
        assertThat(callbacks).extracting(c -> c.getToolDefinition().name())
                .containsExactlyInAnyOrder("list_tasks", "get_task", "create_task", "move_task", "delete_task");
        ToolCallback create = callbacks.stream().filter(c -> c.getToolDefinition().name().equals("create_task")).findFirst().orElseThrow();
        assertThat(create.getToolDefinition().inputSchema())
                .contains("\"title\"").contains("\"dueDate\"").doesNotContain("context")
                .contains("\"required\" : [ \"title\" ]");
    }

    @Test
    void theCallbackRunsTheToolFromJsonArguments() {
        ToolCallback move = Arrays.stream(ToolCallbacks.from(tools))
                .filter(c -> c.getToolDefinition().name().equals("move_task")).findFirst().orElseThrow();
        long id = board.create(new NewTask("a", null, null, LocalDate.of(2027, 1, 10))).id();
        String result = move.call("{\"id\": " + id + ", \"status\": \"DONE\"}", context);
        assertThat(result).contains("\"status\":\"DONE\"").contains("\"dueDate\":\"2027-01-10\"");
        assertThat(board.get(id).status()).isEqualTo(Status.DONE);
        assertThat(log.entries()).singleElement().extracting(ActionLog.Entry::tool).isEqualTo("move_task");
    }

    @Test
    void parsesStatuses() {
        assertThat(BoardTools.parseStatus("to-do")).isEqualTo(Status.TODO);
        assertThat(BoardTools.parseStatus(" completed ")).isEqualTo(Status.DONE);
        assertThatThrownBy(() -> BoardTools.parseStatus("x")).isInstanceOf(IllegalArgumentException.class);
    }
}
