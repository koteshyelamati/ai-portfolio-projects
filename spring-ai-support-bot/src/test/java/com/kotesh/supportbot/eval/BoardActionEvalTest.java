package com.kotesh.supportbot.eval;

import static org.assertj.core.api.Assertions.assertThat;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.kotesh.supportbot.board.ActionLog;
import com.kotesh.supportbot.board.BoardAgent;
import com.kotesh.supportbot.board.InMemoryTaskBoard;
import com.kotesh.supportbot.board.TaskBoard.NewTask;
import com.kotesh.supportbot.board.TaskBoard.Priority;
import com.kotesh.supportbot.board.TaskBoard.Status;
import com.kotesh.supportbot.board.TaskBoard.Task;
import com.kotesh.supportbot.chat.ChatService;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Clock;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.core.io.ClassPathResource;

/**
 * Runs every case in {@code eval/board-cases.jsonl} through {@link ChatService} with the offline
 * models and an in-memory board, and checks:
 *
 * <ul>
 *   <li><em>route</em>: the message went to the articles or the board as expected;</li>
 *   <li><em>tools</em>: exactly the expected tool calls ran, in order, and the expected number
 *       of them failed;</li>
 *   <li><em>confirm</em>: a delete is pending exactly when expected, and confirming or rejecting
 *       it ({@code "confirm"}) goes through;</li>
 *   <li><em>state</em>: the board afterwards (task count; title, status, priority and due date
 *       of named tasks) and, if given, a phrase in the reply.</li>
 * </ul>
 *
 * Writes {@code target/eval-board-report.md}; every case must pass.
 */
@SpringBootTest(properties = "support-bot.board.mode=memory")
class BoardActionEvalTest {

    record Outcome(String message, boolean route, boolean tools, boolean confirm, boolean state, String reply,
                   List<String> called) {
        boolean passed() {
            return route && tools && confirm && state;
        }
    }

    @Autowired
    ChatService chat;

    @Autowired
    BoardAgent agent;

    @Autowired
    InMemoryTaskBoard board;

    @Autowired
    Clock clock;

    @Test
    void offlineAgentPassesEveryCase() throws IOException {
        var mapper = new ObjectMapper();
        var outcomes = new ArrayList<Outcome>();
        String text = new ClassPathResource("eval/board-cases.jsonl").getContentAsString(StandardCharsets.UTF_8);
        for (String line : text.split("\n")) {
            if (!line.isBlank()) {
                outcomes.add(run(mapper.readTree(line)));
            }
        }
        writeReport(outcomes);

        assertThat(outcomes).hasSizeGreaterThanOrEqualTo(20);
        assertThat(outcomes).filteredOn(o -> !o.passed()).extracting(Outcome::message).isEmpty();
    }

    private Outcome run(JsonNode c) {
        board.clear();
        LocalDate today = LocalDate.now(clock);
        for (JsonNode t : c.path("setup")) {
            Task created = board.create(new NewTask(t.get("title").asText(), null,
                    t.has("priority") ? Priority.valueOf(t.get("priority").asText()) : null,
                    t.has("dueInDays") ? today.plusDays(t.get("dueInDays").asLong()) : null));
            if (t.has("status")) {
                board.move(created.id(), Status.valueOf(t.get("status").asText()));
            }
        }

        String message = c.get("message").asText();
        ChatService.Reply reply = chat.reply(message, List.of());

        boolean route = reply.mode().name().equals(c.get("mode").asText());
        List<String> called = reply.actions().stream().map(ActionLog.Entry::tool).toList();
        var expectedTools = new ArrayList<String>();
        c.path("tools").forEach(n -> expectedTools.add(n.asText()));
        long failed = reply.actions().stream().filter(a -> !a.ok()).count();
        boolean tools = called.equals(expectedTools) && failed == c.path("failed").asInt(0);

        boolean expectPending = c.path("pending").asBoolean(false);
        boolean confirm = (reply.pending() != null) == expectPending;
        if (confirm && c.has("confirm")) {
            confirm = agent.confirm(reply.pending().id(), c.get("confirm").asBoolean()).isPresent();
        }

        boolean state = !c.has("contains") || reply.answer().contains(c.get("contains").asText());
        JsonNode expected = c.path("state");
        if (expected.has("count")) {
            state &= board.list(null, false).size() == expected.get("count").asInt();
        }
        for (Iterator<Map.Entry<String, JsonNode>> it = expected.path("tasks").fields(); it.hasNext(); ) {
            var e = it.next();
            state &= matches(Long.parseLong(e.getKey()), e.getValue(), today);
        }
        return new Outcome(message, route, tools, confirm, state, reply.answer(), called);
    }

    private boolean matches(long id, JsonNode expect, LocalDate today) {
        Task task = board.list(null, false).stream().filter(t -> t.id() == id).findFirst().orElse(null);
        if (task == null) {
            return false;
        }
        boolean ok = true;
        if (expect.has("title")) {
            ok &= task.title().equals(expect.get("title").asText());
        }
        if (expect.has("status")) {
            ok &= task.status().name().equals(expect.get("status").asText());
        }
        if (expect.has("priority")) {
            ok &= task.priority().name().equals(expect.get("priority").asText());
        }
        if (expect.has("dueInDays")) {
            ok &= today.plusDays(expect.get("dueInDays").asLong()).equals(task.dueDate());
        }
        return ok;
    }

    private static void writeReport(List<Outcome> outcomes) throws IOException {
        long passed = outcomes.stream().filter(Outcome::passed).count();
        var md = new StringBuilder("# Board actions eval (offline models, in-memory board)\n\n");
        md.append(String.format("| Metric | Value |%n|---|---|%n| Cases | %d |%n", outcomes.size()));
        md.append(String.format("| Route | %d/%d |%n", outcomes.stream().filter(Outcome::route).count(), outcomes.size()));
        md.append(String.format("| Tool calls | %d/%d |%n", outcomes.stream().filter(Outcome::tools).count(), outcomes.size()));
        md.append(String.format("| Confirmations | %d/%d |%n", outcomes.stream().filter(Outcome::confirm).count(), outcomes.size()));
        md.append(String.format("| Board state and reply | %d/%d |%n", outcomes.stream().filter(Outcome::state).count(), outcomes.size()));
        md.append(String.format("| Passed | %d/%d |%n%n", passed, outcomes.size()));
        md.append("| Message | Tools called | OK | Reply |\n|---|---|---|---|\n");
        for (Outcome o : outcomes) {
            md.append("| ").append(o.message().replace("|", "\\|")).append(" | ")
                    .append(o.called().isEmpty() ? "-" : String.join(", ", o.called())).append(" | ")
                    .append(o.passed() ? "✅" : "❌ " + failures(o)).append(" | ")
                    .append(o.reply().replace("|", "\\|").replace("\n", " ")).append(" |\n");
        }
        Path out = Path.of("target", "eval-board-report.md");
        Files.createDirectories(out.getParent());
        Files.writeString(out, md.toString());
        System.out.println(md);
    }

    private static String failures(Outcome o) {
        var parts = new ArrayList<String>();
        if (!o.route()) parts.add("route");
        if (!o.tools()) parts.add("tools");
        if (!o.confirm()) parts.add("confirm");
        if (!o.state()) parts.add("state");
        return String.join(", ", parts);
    }
}
