package com.kotesh.supportbot.board;

import com.kotesh.supportbot.board.PendingActions.PendingAction;
import com.kotesh.supportbot.board.TaskBoard.TaskBoardException;
import com.kotesh.supportbot.board.TaskBoard.TaskNotFoundException;
import com.kotesh.supportbot.chat.SupportService.Role;
import com.kotesh.supportbot.chat.SupportService.Turn;
import java.time.Clock;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import org.springframework.ai.chat.client.ChatClient;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.messages.Message;
import org.springframework.ai.chat.messages.UserMessage;

/**
 * Acts on the board: sends the message to a chat model with the {@link BoardTools}, and
 * reports the reply together with the tool calls that ran and the delete waiting for a yes, if
 * any. {@link #confirm} carries out or drops that delete; the model isn't involved, so a
 * confirmation can't be talked into deleting a different task.
 */
public class BoardAgent {

    public static final String SYSTEM = """
            You help people work with their task board through the tools you have.
            Today is %s. Columns are TODO (To do), IN_PROGRESS (In progress) and DONE.
            Use the tools for anything about the board's tasks; never say a task was created, moved
            or deleted unless a tool result says so. If a tool returns an error, tell the user what it says.
            delete_task only asks for a delete: tell the user it is waiting for their confirmation.
            Refer to tasks by id and title. Keep replies short.""";

    /** What a request did. {@code pending} is null unless a delete is waiting for a yes. */
    public record Result(String reply, List<ActionLog.Entry> actions, PendingAction pending) {
    }

    /** The outcome of a confirmation: whether the task was deleted, and a line for the user. */
    public record Confirmation(String actionId, boolean approved, boolean deleted, long taskId, String message) {
    }

    private final ChatClient chatClient;
    private final BoardTools tools;
    private final PendingActions pending;
    private final TaskBoard board;
    private final Clock clock;

    public BoardAgent(ChatClient chatClient, BoardTools tools, PendingActions pending, TaskBoard board, Clock clock) {
        this.chatClient = chatClient;
        this.tools = tools;
        this.pending = pending;
        this.board = board;
        this.clock = clock;
    }

    public Result act(String message, List<Turn> history) {
        var log = new ActionLog();
        String reply = chatClient.prompt()
                .system(SYSTEM.formatted(LocalDate.now(clock)))
                .messages(messages(history))
                .user(message)
                .tools(tools)
                .toolContext(log.asToolContext())
                .call()
                .content();
        return new Result(reply == null ? "" : reply.strip(), log.entries(), log.pending());
    }

    /** Empty when the id is unknown, already used or expired. */
    public Optional<Confirmation> confirm(String actionId, boolean approved) {
        return pending.take(actionId).map(action -> {
            String task = action.taskId() + " \u201c" + action.title() + "\u201d";
            if (!approved) {
                return new Confirmation(action.id(), false, false, action.taskId(), "Kept task " + task + ".");
            }
            try {
                board.delete(action.taskId());
                return new Confirmation(action.id(), true, true, action.taskId(), "Deleted task " + task + ".");
            } catch (TaskNotFoundException e) {
                return new Confirmation(action.id(), true, false, action.taskId(), "Task " + task + " was already gone.");
            } catch (TaskBoardException e) {
                return new Confirmation(action.id(), true, false, action.taskId(),
                        "Couldn't delete task " + task + ": " + e.getMessage());
            }
        });
    }

    private static List<Message> messages(List<Turn> history) {
        var messages = new ArrayList<Message>();
        for (Turn turn : history) {
            messages.add(turn.role() == Role.USER ? new UserMessage(turn.content()) : new AssistantMessage(turn.content()));
        }
        return messages;
    }
}
