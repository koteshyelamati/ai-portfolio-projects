package com.kotesh.supportbot.chat;

import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * Decides whether a message asks about the board (answer from the help articles) or asks the
 * bot to do something on it (call the board tools). Rules, not a model, so the same message
 * always goes the same way and the choice costs nothing:
 *
 * <ul>
 *   <li>"How do I delete a task?", "Can I restore a task?", "What does overdue mean?" are
 *       questions: {@link Intent#ANSWER}.</li>
 *   <li>A command verb first, optionally after "please" / "can you" ("delete task 4", "can you
 *       show overdue tasks?"), about tasks or a task id: {@link Intent#ACTION}.</li>
 *   <li>"Which tasks are overdue?", "What tasks are in progress?" ask about the board's
 *       contents, not how it works, and so does "What's on the board?": {@link Intent#ACTION}.</li>
 * </ul>
 */
public final class IntentRouter {

    public enum Intent { ANSWER, ACTION }

    private static final Set<String> COMMAND_VERBS = Set.of("list", "show", "display", "get", "find", "open",
            "create", "add", "make", "new", "move", "mark", "set", "start", "finish", "complete", "close", "reopen",
            "delete", "remove");
    /** Requests addressed to the bot: what follows is read as a command. */
    private static final List<String> REQUEST_PREFIXES = List.of("please", "can you", "could you", "would you",
            "will you", "i want you to", "i'd like you to", "i would like you to", "go ahead and", "now");
    private static final Pattern TASK_REF = Pattern.compile("\\b(tasks?|cards?|board|todos?|to-dos?)\\b|#\\d+");
    private static final Pattern BOARD_STATE = Pattern.compile(
            "\\b(overdue|late|to ?do|in progress|done|finished|completed|open|on the board|due|my|high priority|low priority)\\b");
    /** Words that make a "what/which ... tasks" message about the rules, not the contents. */
    private static final Pattern ABOUT_RULES = Pattern.compile(
            "\\b(mean|means|happens?|work|works|count|counts|differ|difference|why|should|allowed|possible|can i|do i)\\b");

    private IntentRouter() {
    }

    public static Intent route(String message) {
        String text = message.toLowerCase(Locale.ROOT).strip().replaceAll("\\s+", " ");
        boolean stripped = true;
        while (stripped) {
            stripped = false;
            for (String prefix : REQUEST_PREFIXES) {
                if (text.startsWith(prefix + " ") || text.startsWith(prefix + ",")) {
                    text = text.substring(prefix.length()).replaceFirst("^[ ,]+", "");
                    stripped = true;
                }
            }
        }
        String first = text.split("[^a-z']+", 2)[0];
        if (COMMAND_VERBS.contains(first) && TASK_REF.matcher(text).find()) {
            return Intent.ACTION;
        }
        if ((first.equals("which") || first.equals("what") || first.equals("what's")) && text.matches(".*\\btasks\\b.*")
                && BOARD_STATE.matcher(text).find() && !ABOUT_RULES.matcher(text).find()) {
            return Intent.ACTION;
        }
        if (text.matches("^what('s| is) on (the|my) board\\b.*")) {
            return Intent.ACTION;
        }
        return Intent.ANSWER;
    }
}
