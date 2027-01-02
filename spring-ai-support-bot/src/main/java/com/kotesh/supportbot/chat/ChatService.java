package com.kotesh.supportbot.chat;

import com.kotesh.supportbot.board.ActionLog;
import com.kotesh.supportbot.board.BoardAgent;
import com.kotesh.supportbot.board.PendingActions.PendingAction;
import com.kotesh.supportbot.chat.IntentRouter.Intent;
import com.kotesh.supportbot.chat.SupportService.Citation;
import com.kotesh.supportbot.chat.SupportService.Turn;
import java.time.Instant;
import java.util.List;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.stereotype.Service;

/**
 * The entry point for a chat message: {@link IntentRouter} decides whether it is a question
 * for the help articles ({@link SupportService}) or a command for the board
 * ({@link BoardAgent}). Without a board ({@code support-bot.board.mode=none}) commands get
 * {@link #NO_BOARD}.
 */
@Service
public class ChatService {

    public static final String NO_BOARD = "I'm not connected to a task board here, so I can only answer questions "
            + "from the help articles. Ask how something works, or do it on the board itself.";

    public enum Mode { ANSWER, ACTION }

    /** A delete waiting for a yes, as the client sees it. */
    public record Pending(String id, String tool, long taskId, String title, Instant expiresAt) {
        static Pending of(PendingAction a) {
            return a == null ? null : new Pending(a.id(), a.tool(), a.taskId(), a.title(), a.expiresAt());
        }
    }

    /**
     * One reply. ANSWER replies carry citations; ACTION replies carry the tool calls that ran and
     * {@code pending} when a delete needs confirming.
     */
    public record Reply(Mode mode, String answer, boolean grounded, List<Citation> citations, List<Citation> retrieved,
                        List<ActionLog.Entry> actions, Pending pending) {
    }

    private final SupportService support;
    private final ObjectProvider<BoardAgent> agent;

    public ChatService(SupportService support, ObjectProvider<BoardAgent> agent) {
        this.support = support;
        this.agent = agent;
    }

    public Reply reply(String message, List<Turn> history) {
        if (IntentRouter.route(message) == Intent.ACTION) {
            BoardAgent board = agent.getIfAvailable();
            if (board == null) {
                return new Reply(Mode.ACTION, NO_BOARD, false, List.of(), List.of(), List.of(), null);
            }
            BoardAgent.Result result = board.act(message, history);
            return new Reply(Mode.ACTION, result.reply(), false, List.of(), List.of(), result.actions(),
                    Pending.of(result.pending()));
        }
        SupportService.Answer answer = support.answer(message, history);
        return new Reply(Mode.ANSWER, answer.answer(), answer.grounded(), answer.citations(), answer.retrieved(),
                List.of(), null);
    }

    public boolean boardConnected() {
        return agent.getIfAvailable() != null;
    }
}
