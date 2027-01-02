package com.kotesh.supportbot.ai;

import java.time.LocalDate;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Reads board commands out of a message for the offline {@link BoardCommandModel}: which tool
 * to call and with what arguments. Several commands can be joined with "and", "then" or ";"
 * ("start task 2 and delete task 5"). A clause that isn't a command is skipped, so a message
 * with none gives an empty list.
 *
 * <p>Understood: listing (by column, overdue), showing a task by id, creating one (title in
 * quotes or after "called"/"titled", optional "high/medium/low priority" and "due yyyy-MM-dd /
 * today / tomorrow / in N days / in N weeks"), moving by id ("move task 3 to done", "mark #3
 * as in progress", "start/finish/reopen task 3") and deleting by id.
 */
public final class BoardCommandParser {

    /** One tool call: the tool's name and its arguments, in the tools' own parameter names. */
    public record Command(String tool, Map<String, Object> arguments) {
    }

    private static final Pattern CLAUSE_SPLIT = Pattern.compile(
            "\\s*(?:;\\s*(?:and\\s+)?(?:then\\s+)?|,?\\s+and then\\s+|,?\\s+then\\s+|,?\\s+and\\s+(?=(?:please\\s+)?(?:move|mark|set|start|finish|complete|close|reopen|delete|remove|create|add|show|list)\\b))\\s*");
    private static final Pattern POLITE = Pattern.compile(
            "^(?:(?:please|can you|could you|would you|will you|go ahead and|now|i want you to|i'd like you to)[ ,]+)+", Pattern.CASE_INSENSITIVE);
    private static final Pattern ID = Pattern.compile("(?:\\b(?:task|card)\\s*(?:number\\s*)?#?|#)(\\d+)\\b");
    private static final Pattern QUOTED = Pattern.compile("[\"“”'‘’]([^\"“”]+?)[\"“”'‘’](?=\\s|$|[.,!?])");
    private static final Pattern PRIORITY = Pattern.compile("\\s*,?\\s*(?:with\\s+(?:a\\s+)?|at\\s+)?\\b(high|medium|low)\\s+priority\\b|\\s*,?\\s*\\bpriority\\s*(?:is\\s+|of\\s+|:\\s*)?(high|medium|low)\\b");
    private static final Pattern DUE = Pattern.compile(
            "\\s*,?\\s*\\b(?:due|by|for)\\s+(?:on\\s+)?(\\d{4}-\\d{2}-\\d{2}|today|tomorrow|in\\s+(\\d+)\\s+(days?|weeks?))\\b");
    private static final Pattern CREATE_PREFIX = Pattern.compile(
            "^(?:create|add|make|new)\\b(?:\\s+me)?(?:\\s+(?:a|an))?(?:\\s+new)?\\s*(?:task|card|to-?do)?\\b\\s*(?:(?:called|titled|named|for|to|with the title|with title)\\b)?\\s*:?\\s*",
            Pattern.CASE_INSENSITIVE);
    private static final Pattern MOVE = Pattern.compile(
            "^(?:move|put|set|mark)\\b.*?(?:\\bto\\b|\\binto\\b|\\bas\\b|\\bin\\b)\\s+(?:the\\s+)?(to ?do|to-do|in[ -]progress|doing|done|finished|complete(?:d)?)\\b");
    private static final Pattern MARK_BARE = Pattern.compile("^mark\\b.*?\\b(done|finished|complete(?:d)?|in[ -]progress|to ?do)\\b");

    private final java.util.function.Supplier<LocalDate> today;

    public BoardCommandParser(java.util.function.Supplier<LocalDate> today) {
        this.today = today;
    }

    public List<Command> parse(String message) {
        var commands = new ArrayList<Command>();
        for (String clause : split(message.strip())) {
            Command c = parseClause(clause);
            if (c != null) {
                commands.add(c);
            }
        }
        return commands;
    }

    /** Splits on "and"/"then"/";" outside quotes, so a quoted title keeps its "and". */
    static List<String> split(String message) {
        var parts = new ArrayList<String>();
        Matcher quotes = QUOTED.matcher(message);
        var protectedSpans = new ArrayList<int[]>();
        while (quotes.find()) {
            protectedSpans.add(new int[] {quotes.start(), quotes.end()});
        }
        Matcher m = CLAUSE_SPLIT.matcher(message);
        int start = 0;
        while (m.find()) {
            int at = m.start();
            boolean inside = protectedSpans.stream().anyMatch(s -> at > s[0] && at < s[1]);
            if (!inside) {
                parts.add(message.substring(start, m.start()));
                start = m.end();
            }
        }
        parts.add(message.substring(start));
        return parts.stream().map(String::strip).filter(p -> !p.isEmpty()).toList();
    }

    private Command parseClause(String original) {
        String clause = POLITE.matcher(original.strip()).replaceFirst("");
        String text = clause.toLowerCase(Locale.ROOT).replaceAll("[?!.]+$", "").strip();
        String first = text.split("[^a-z']+", 2)[0];
        Long id = id(text);

        switch (first) {
            case "delete", "remove" -> {
                return id == null ? null : new Command("delete_task", Map.of("id", id));
            }
            case "start" -> {
                return id == null ? null : move(id, "IN_PROGRESS");
            }
            case "finish", "complete", "close" -> {
                return id == null ? null : move(id, "DONE");
            }
            case "reopen" -> {
                return id == null ? null : move(id, "TODO");
            }
            case "create", "add", "make", "new" -> {
                return create(clause);
            }
            default -> {
                // fall through to the patterns below
            }
        }
        if (id != null) {
            Matcher move = MOVE.matcher(text);
            if (move.find()) {
                return move(id, status(move.group(1)));
            }
            Matcher mark = MARK_BARE.matcher(text);
            if (mark.find()) {
                return move(id, status(mark.group(1)));
            }
            if (first.matches("show|get|open|find|display|what|what's|details")) {
                return new Command("get_task", Map.of("id", id));
            }
            return null;
        }
        boolean aboutTasks = text.matches(".*\\b(tasks|cards|board|todos)\\b.*");
        if (aboutTasks && first.matches("list|show|display|get|find|what|what's|which")) {
            var args = new LinkedHashMap<String, Object>();
            String column = listStatus(text);
            if (column != null) {
                args.put("status", column);
            }
            if (text.matches(".*\\b(overdue|late|past due)\\b.*")) {
                args.put("overdueOnly", true);
            }
            return new Command("list_tasks", args);
        }
        return null;
    }

    private Command create(String clause) {
        var args = new LinkedHashMap<String, Object>();
        String rest = clause.replaceAll("[?!.]+$", "");
        Matcher p = PRIORITY.matcher(rest.toLowerCase(Locale.ROOT));
        String priority = null;
        if (p.find()) {
            priority = (p.group(1) != null ? p.group(1) : p.group(2)).toUpperCase(Locale.ROOT);
            rest = rest.substring(0, p.start()) + rest.substring(p.end());
        }
        Matcher d = DUE.matcher(rest.toLowerCase(Locale.ROOT));
        String due = null;
        if (d.find()) {
            due = date(d.group(1), d.group(2), d.group(3));
            rest = rest.substring(0, d.start()) + rest.substring(d.end());
        }
        String title;
        Matcher q = QUOTED.matcher(clause);
        if (q.find()) {
            title = q.group(1).strip();
        } else {
            title = CREATE_PREFIX.matcher(rest.strip()).replaceFirst("").strip();
        }
        title = title.replaceAll("^[\\s,:;-]+|[\\s,:;-]+$", "");
        if (title.isEmpty()) {
            return null;
        }
        args.put("title", title);
        if (priority != null) {
            args.put("priority", priority);
        }
        if (due != null) {
            args.put("dueDate", due);
        }
        return new Command("create_task", args);
    }

    private String date(String value, String amount, String unit) {
        LocalDate now = today.get();
        return switch (value.startsWith("in") ? "in" : value) {
            case "today" -> now.toString();
            case "tomorrow" -> now.plusDays(1).toString();
            case "in" -> (unit.startsWith("week") ? now.plusWeeks(Long.parseLong(amount)) : now.plusDays(Long.parseLong(amount))).toString();
            default -> value;
        };
    }

    private static Command move(long id, String status) {
        var args = new LinkedHashMap<String, Object>();
        args.put("id", id);
        args.put("status", status);
        return new Command("move_task", args);
    }

    private static Long id(String text) {
        Matcher m = ID.matcher(text);
        return m.find() ? Long.parseLong(m.group(1)) : null;
    }

    static String status(String words) {
        String w = words.replace('-', ' ').replaceAll("\\s+", " ");
        return switch (w) {
            case "todo", "to do" -> "TODO";
            case "in progress", "doing" -> "IN_PROGRESS";
            default -> "DONE";
        };
    }

    private static String listStatus(String text) {
        if (text.matches(".*\\b(in[ -]progress|doing|started)\\b.*")) {
            return "IN_PROGRESS";
        }
        if (text.matches(".*\\b(done|finished|completed)\\b.*")) {
            return "DONE";
        }
        if (text.matches(".*\\b(to ?do|to-do|not started)\\b.*") && !text.matches(".*\\bhave to do\\b.*")) {
            return "TODO";
        }
        return null;
    }
}
