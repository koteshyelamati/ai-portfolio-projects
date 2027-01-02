package com.kotesh.supportbot.ai;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.kotesh.supportbot.ai.BoardCommandParser.Command;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.StringJoiner;
import java.util.UUID;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.messages.Message;
import org.springframework.ai.chat.messages.ToolResponseMessage;
import org.springframework.ai.chat.messages.UserMessage;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.chat.model.ChatResponse;
import org.springframework.ai.chat.model.Generation;
import org.springframework.ai.chat.prompt.ChatOptions;
import org.springframework.ai.chat.prompt.Prompt;
import org.springframework.ai.model.tool.DefaultToolExecutionEligibilityPredicate;
import org.springframework.ai.model.tool.ToolCallingChatOptions;
import org.springframework.ai.model.tool.ToolCallingManager;
import org.springframework.ai.model.tool.ToolExecutionEligibilityPredicate;
import org.springframework.ai.model.tool.ToolExecutionResult;

/**
 * An offline {@link ChatModel} that calls the board tools the way a hosted model would: it
 * reads the commands in the last user message ({@link BoardCommandParser}) and answers with an
 * {@link AssistantMessage} carrying one {@link AssistantMessage.ToolCall} per command. Like
 * Spring AI's own chat models, it then runs those calls through the {@link ToolCallingManager}
 * (unless the caller turned internal tool execution off) and is called again with the tool
 * results, which it turns into the reply. It never says a task was changed unless a tool
 * result says so.
 */
public class BoardCommandModel implements ChatModel {

    public static final String HELP = "I can list tasks (\"show overdue tasks\"), show one (\"show task 3\"), "
            + "create one (\"add a task called \\\"Write notes\\\" due 2027-01-10\"), move one (\"move task 3 to done\") "
            + "or delete one (\"delete task 4\", after you confirm). For questions about how the board works, just ask.";

    /** Tool rounds per request; a model that keeps calling tools is stopped here. */
    static final int MAX_ROUNDS = 4;

    private final BoardCommandParser parser;
    private final ToolCallingManager toolCallingManager;
    private final ToolExecutionEligibilityPredicate eligibility = new DefaultToolExecutionEligibilityPredicate();
    private final ObjectMapper mapper = new ObjectMapper();

    public BoardCommandModel(BoardCommandParser parser, ToolCallingManager toolCallingManager) {
        this.parser = parser;
        this.toolCallingManager = toolCallingManager;
    }

    @Override
    public ChatOptions getDefaultOptions() {
        return ToolCallingChatOptions.builder().build();
    }

    @Override
    public ChatResponse call(Prompt prompt) {
        Prompt current = prompt;
        for (int round = 0; ; round++) {
            ChatResponse response = respond(current.getInstructions());
            if (round >= MAX_ROUNDS || !eligibility.isToolExecutionRequired(current.getOptions(), response)) {
                return response;
            }
            ToolExecutionResult result = toolCallingManager.executeToolCalls(current, response);
            if (result.returnDirect()) {
                return ChatResponse.builder().from(response).generations(ToolExecutionResult.buildGenerations(result)).build();
            }
            current = new Prompt(result.conversationHistory(), current.getOptions());
        }
    }

    /** One model turn: tool calls for a new message, or the reply once tool results are in. */
    ChatResponse respond(List<Message> messages) {
        Message last = messages.isEmpty() ? null : messages.getLast();
        if (last instanceof ToolResponseMessage) {
            return reply(summarize(messages));
        }
        String text = last instanceof UserMessage user ? user.getText() : "";
        List<Command> commands = parser.parse(text == null ? "" : text);
        if (commands.isEmpty()) {
            return reply(HELP);
        }
        var calls = new ArrayList<AssistantMessage.ToolCall>();
        for (Command c : commands) {
            calls.add(new AssistantMessage.ToolCall("call_" + UUID.randomUUID().toString().substring(0, 8), "function",
                    c.tool(), json(c.arguments())));
        }
        return new ChatResponse(List.of(new Generation(AssistantMessage.builder().content("").toolCalls(calls).build())));
    }

    /** The reply for the tool results after the last user message, one line or block per call. */
    String summarize(List<Message> messages) {
        Map<String, AssistantMessage.ToolCall> calls = new HashMap<>();
        var results = new ArrayList<ToolResponseMessage.ToolResponse>();
        for (int i = messages.size() - 1; i >= 0 && !(messages.get(i) instanceof UserMessage); i--) {
            Message m = messages.get(i);
            if (m instanceof ToolResponseMessage t) {
                results.addAll(0, t.getResponses());
            } else if (m instanceof AssistantMessage a && a.hasToolCalls()) {
                a.getToolCalls().forEach(c -> calls.put(c.id(), c));
            }
        }
        var out = new StringJoiner("\n\n");
        for (ToolResponseMessage.ToolResponse r : results) {
            AssistantMessage.ToolCall call = calls.get(r.id());
            out.add(describe(r.name(), call == null ? mapper.createObjectNode() : read(call.arguments()), read(r.responseData())));
        }
        return out.toString();
    }

    private String describe(String tool, JsonNode args, JsonNode result) {
        if (result.hasNonNull("error")) {
            return "I couldn't do that: " + result.get("error").asText();
        }
        return switch (tool) {
            case "list_tasks" -> list(args, result);
            case "get_task" -> "Task " + task(result.get("task")) + ".";
            case "create_task" -> "Created task " + task(result.get("task")) + ".";
            case "move_task" -> {
                JsonNode t = result.get("task");
                yield "Moved task " + t.get("id").asLong() + " \u201c" + t.get("title").asText() + "\u201d to "
                        + column(t.get("status").asText()) + ".";
            }
            case "delete_task" -> {
                JsonNode t = result.get("task");
                yield "Task " + t.get("id").asLong() + " \u201c" + t.get("title").asText()
                        + "\u201d will be deleted once you confirm. Deleting can't be undone.";
            }
            default -> "Done.";
        };
    }

    private String list(JsonNode args, JsonNode result) {
        var filter = new StringJoiner(" ");
        if (args.path("overdueOnly").asBoolean(false)) {
            filter.add("overdue");
        }
        String status = args.path("status").asText("");
        String where = status.isBlank() ? "" : " in " + column(BoardCommandParser.status(status.toLowerCase(Locale.ROOT).replace('_', ' ')));
        String kind = filter.length() == 0 ? "" : filter + " ";
        int count = result.path("count").asInt();
        if (count == 0) {
            return "There are no " + kind + "tasks" + where + ".";
        }
        var text = new StringBuilder(count == 1 ? "There is 1 " + kind + "task" + where + ":"
                : "There are " + count + " " + kind + "tasks" + where + ":");
        for (JsonNode t : result.path("tasks")) {
            text.append("\n- ").append(task(t));
        }
        return text.toString();
    }

    /** "3 “Ship it” (In progress, High priority, due 2027-01-10, overdue)" */
    private static String task(JsonNode t) {
        var details = new StringJoiner(", ", " (", ")");
        details.add(column(t.path("status").asText()));
        details.add(capitalize(t.path("priority").asText()) + " priority");
        if (t.hasNonNull("dueDate")) {
            details.add("due " + t.get("dueDate").asText());
        }
        if (t.path("overdue").asBoolean(false)) {
            details.add("overdue");
        }
        return t.path("id").asLong() + " \u201c" + t.path("title").asText() + "\u201d" + details;
    }

    /** The column name the board shows for a status. */
    static String column(String status) {
        return switch (status) {
            case "TODO" -> "To do";
            case "IN_PROGRESS" -> "In progress";
            case "DONE" -> "Done";
            default -> status;
        };
    }

    private static String capitalize(String s) {
        return s.isEmpty() ? s : s.charAt(0) + s.substring(1).toLowerCase(Locale.ROOT);
    }

    private static ChatResponse reply(String text) {
        return new ChatResponse(List.of(new Generation(new AssistantMessage(text))));
    }

    private String json(Map<String, Object> args) {
        try {
            return mapper.writeValueAsString(args);
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }

    private JsonNode read(String json) {
        try {
            return json == null || json.isBlank() ? mapper.createObjectNode() : mapper.readTree(json);
        } catch (Exception e) {
            return mapper.createObjectNode().put("error", "unreadable tool result");
        }
    }
}
