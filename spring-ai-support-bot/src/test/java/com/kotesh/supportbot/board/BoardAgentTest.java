package com.kotesh.supportbot.board;

import static org.assertj.core.api.Assertions.assertThat;

import com.kotesh.supportbot.ai.BoardCommandModel;
import com.kotesh.supportbot.ai.BoardCommandParser;
import com.kotesh.supportbot.board.TaskBoard.NewTask;
import com.kotesh.supportbot.chat.SupportService.Role;
import com.kotesh.supportbot.chat.SupportService.Turn;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.ai.chat.client.ChatClient;
import org.springframework.ai.chat.messages.SystemMessage;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.chat.model.ChatResponse;
import org.springframework.ai.chat.prompt.Prompt;
import org.springframework.ai.model.tool.ToolCallingManager;

class BoardAgentTest {

    static final Clock CLOCK = Clock.fixed(Instant.parse("2027-01-02T10:00:00Z"), ZoneOffset.UTC);
    final InMemoryTaskBoard board = new InMemoryTaskBoard(CLOCK);
    final PendingActions pending = new PendingActions(CLOCK, Duration.ofMinutes(15));
    final BoardTools tools = new BoardTools(board, pending);
    final BoardCommandModel model = new BoardCommandModel(new BoardCommandParser(() -> LocalDate.now(CLOCK)),
            ToolCallingManager.builder().build());
    final BoardAgent agent = new BoardAgent(ChatClient.builder(model).build(), tools, pending, board, CLOCK);

    @Test
    void reportsTheToolCalls() {
        var result = agent.act("add a task called \"Plan\" and show tasks", List.of());
        assertThat(result.actions()).extracting(ActionLog.Entry::tool).containsExactly("create_task", "list_tasks");
        assertThat(result.actions()).allMatch(ActionLog.Entry::ok);
        assertThat(result.pending()).isNull();
        assertThat(result.reply()).startsWith("Created task 1");
    }

    @Test
    void aDeleteWaitsAndIsConfirmedOnce() {
        board.create(new NewTask("Old report", null, null, null));
        var result = agent.act("delete task 1", List.of());
        assertThat(result.pending()).isNotNull();
        assertThat(board.list(null, false)).hasSize(1);

        var confirmation = agent.confirm(result.pending().id(), true).orElseThrow();
        assertThat(confirmation.deleted()).isTrue();
        assertThat(confirmation.message()).isEqualTo("Deleted task 1 \u201cOld report\u201d.");
        assertThat(board.list(null, false)).isEmpty();
        assertThat(agent.confirm(result.pending().id(), true)).isEmpty();
    }

    @Test
    void aRejectedDeleteKeepsTheTask() {
        board.create(new NewTask("Old report", null, null, null));
        var result = agent.act("delete task 1", List.of());
        var confirmation = agent.confirm(result.pending().id(), false).orElseThrow();
        assertThat(confirmation.deleted()).isFalse();
        assertThat(confirmation.message()).isEqualTo("Kept task 1 \u201cOld report\u201d.");
        assertThat(board.list(null, false)).hasSize(1);
    }

    @Test
    void aTaskDeletedInTheMeantimeIsReported() {
        board.create(new NewTask("Old report", null, null, null));
        var result = agent.act("delete task 1", List.of());
        board.delete(1);
        var confirmation = agent.confirm(result.pending().id(), true).orElseThrow();
        assertThat(confirmation.deleted()).isFalse();
        assertThat(confirmation.message()).contains("already gone");
    }

    @Test
    void unknownActionIdsAreEmpty() {
        assertThat(agent.confirm("nope", true)).isEmpty();
    }

    @Test
    void theModelGetsTodayAndTheHistory() {
        var prompts = new java.util.ArrayList<Prompt>();
        ChatModel recording = new ChatModel() {
            @Override
            public ChatResponse call(Prompt prompt) {
                prompts.add(prompt);
                return model.call(prompt);
            }
        };
        var recorded = new BoardAgent(ChatClient.builder(recording).build(), tools, pending, board, CLOCK);
        recorded.act("show tasks", List.of(new Turn(Role.USER, "hi"), new Turn(Role.ASSISTANT, "hello")));
        Prompt first = prompts.getFirst();
        assertThat(first.getInstructions().getFirst()).isInstanceOf(SystemMessage.class);
        assertThat(first.getInstructions().getFirst().getText()).contains("Today is 2027-01-02");
        assertThat(first.getInstructions()).hasSize(4);
    }
}
