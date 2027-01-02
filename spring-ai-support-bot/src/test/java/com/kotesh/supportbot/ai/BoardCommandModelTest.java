package com.kotesh.supportbot.ai;

import static org.assertj.core.api.Assertions.assertThat;

import com.kotesh.supportbot.board.ActionLog;
import com.kotesh.supportbot.board.BoardTools;
import com.kotesh.supportbot.board.InMemoryTaskBoard;
import com.kotesh.supportbot.board.PendingActions;
import com.kotesh.supportbot.board.TaskBoard.NewTask;
import com.kotesh.supportbot.board.TaskBoard.Priority;
import com.kotesh.supportbot.board.TaskBoard.Status;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.ai.chat.client.ChatClient;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.messages.UserMessage;
import org.springframework.ai.chat.model.ChatResponse;
import org.springframework.ai.chat.prompt.Prompt;
import org.springframework.ai.model.tool.ToolCallingChatOptions;
import org.springframework.ai.model.tool.ToolCallingManager;
import org.springframework.ai.support.ToolCallbacks;

/** The offline model through a real ChatClient and ToolCallingManager, on an in-memory board. */
class BoardCommandModelTest {

    static final Clock CLOCK = Clock.fixed(Instant.parse("2027-01-02T10:00:00Z"), ZoneOffset.UTC);
    final InMemoryTaskBoard board = new InMemoryTaskBoard(CLOCK);
    final PendingActions pending = new PendingActions(CLOCK, Duration.ofMinutes(15));
    final BoardTools tools = new BoardTools(board, pending);
    final BoardCommandModel model = new BoardCommandModel(new BoardCommandParser(() -> LocalDate.now(CLOCK)),
            ToolCallingManager.builder().build());
    final ChatClient client = ChatClient.builder(model).build();
    final ActionLog log = new ActionLog();

    private String ask(String message) {
        return client.prompt().user(message).tools(tools).toolContext(log.asToolContext()).call().content();
    }

    @Test
    void createsATask() {
        String reply = ask("Add a task called \"Write release notes\" due 2027-01-10 with high priority");
        assertThat(reply).isEqualTo("Created task 1 \u201cWrite release notes\u201d (To do, High priority, due 2027-01-10).");
        assertThat(board.get(1).priority()).isEqualTo(Priority.HIGH);
        assertThat(log.entries()).extracting(ActionLog.Entry::tool).containsExactly("create_task");
    }

    @Test
    void listsOverdueTasks() {
        board.create(new NewTask("Late report", null, Priority.HIGH, LocalDate.of(2026, 12, 31)));
        board.create(new NewTask("Future", null, null, LocalDate.of(2027, 3, 1)));
        assertThat(ask("show overdue tasks")).isEqualTo("""
                There is 1 overdue task:
                - 1 \u201cLate report\u201d (To do, High priority, due 2026-12-31, overdue)""");
        assertThat(ask("which tasks are done?")).isEqualTo("There are no tasks in Done.");
    }

    @Test
    void movesAndReportsErrors() {
        board.create(new NewTask("Ship it", null, null, null));
        assertThat(ask("move task 1 to in progress")).isEqualTo("Moved task 1 \u201cShip it\u201d to In progress.");
        assertThat(board.get(1).status()).isEqualTo(Status.IN_PROGRESS);
        assertThat(ask("mark task 8 as done")).isEqualTo("I couldn't do that: There is no task 8 on the board.");
    }

    @Test
    void deleteWaitsForConfirmation() {
        board.create(new NewTask("Old report", null, null, null));
        assertThat(ask("delete task 1")).isEqualTo(
                "Task 1 \u201cOld report\u201d will be deleted once you confirm. Deleting can't be undone.");
        assertThat(board.list(null, false)).hasSize(1);
        assertThat(log.pending()).isNotNull();
    }

    @Test
    void severalCommandsGetOneReplyEach() {
        board.create(new NewTask("a", null, null, null));
        board.create(new NewTask("b", null, null, null));
        String reply = ask("start task 1 and delete task 2");
        assertThat(reply).isEqualTo("Moved task 1 \u201ca\u201d to In progress.\n\n"
                + "Task 2 \u201cb\u201d will be deleted once you confirm. Deleting can't be undone.");
    }

    @Test
    void noCommandGivesTheHelp() {
        assertThat(ask("hello")).isEqualTo(BoardCommandModel.HELP);
        assertThat(log.entries()).isEmpty();
    }

    @Test
    void withInternalExecutionOffItOnlyReturnsTheCalls() {
        var options = ToolCallingChatOptions.builder().toolCallbacks(ToolCallbacks.from(tools))
                .internalToolExecutionEnabled(false).build();
        ChatResponse response = model.call(new Prompt(List.of(new UserMessage("move task 3 to done")), options));
        AssistantMessage message = response.getResult().getOutput();
        assertThat(message.getToolCalls()).singleElement().satisfies(c -> {
            assertThat(c.name()).isEqualTo("move_task");
            assertThat(c.arguments()).isEqualTo("{\"id\":3,\"status\":\"DONE\"}");
        });
    }

    @Test
    void columnNamesMatchTheBoard() {
        assertThat(BoardCommandModel.column("IN_PROGRESS")).isEqualTo("In progress");
        assertThat(BoardCommandModel.column("TODO")).isEqualTo("To do");
    }
}
