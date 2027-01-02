package com.kotesh.supportbot.board;

import com.kotesh.supportbot.board.PendingActions.PendingAction;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.springframework.ai.chat.model.ToolContext;

/**
 * What the board tools did during one chat request: every call with its arguments and outcome,
 * and the delete waiting for a yes, if one was asked for. The service puts a fresh log in the
 * {@link ToolContext} under {@link #KEY}; the model never sees it.
 */
public final class ActionLog {

    public static final String KEY = "support-bot.actions";

    /** One tool call. {@code ok} is false when the board refused it (unknown id, bad status...). */
    public record Entry(String tool, Map<String, Object> arguments, boolean ok, String result) {
    }

    private final List<Entry> entries = Collections.synchronizedList(new ArrayList<>());
    private volatile PendingAction pending;

    public void record(String tool, Map<String, Object> arguments, boolean ok, String result) {
        entries.add(new Entry(tool, Collections.unmodifiableMap(new LinkedHashMap<>(arguments)), ok, result));
    }

    public void pending(PendingAction action) {
        this.pending = action;
    }

    public List<Entry> entries() {
        synchronized (entries) {
            return List.copyOf(entries);
        }
    }

    public PendingAction pending() {
        return pending;
    }

    public Map<String, Object> asToolContext() {
        return Map.of(KEY, this);
    }

    /** The log in a tool context, or a throwaway one when the caller didn't pass any. */
    static ActionLog from(ToolContext context) {
        if (context != null && context.getContext().get(KEY) instanceof ActionLog log) {
            return log;
        }
        return new ActionLog();
    }
}
