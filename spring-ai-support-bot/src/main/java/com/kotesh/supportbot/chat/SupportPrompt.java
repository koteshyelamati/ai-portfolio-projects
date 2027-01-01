package com.kotesh.supportbot.chat;

import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * The text format of the question and its context, shared by {@link SupportService} (which
 * writes it) and the offline model (which reads it back).
 *
 * <pre>
 * Help article sections:
 *
 * [1] Tasks and statuses — Delete a task
 * Choose Delete on a card and confirm. ...
 *
 * Question: How do I delete a task?
 * </pre>
 */
public final class SupportPrompt {

    public static final String SYSTEM = """
            You are the support assistant for a team task board (columns To do, In progress and Done, \
            with priorities, due dates and a REST API).
            Answer only from the numbered help article sections in the user's message.
            After every sentence that uses a section, cite it as [n] with that section's number.
            Keep answers short: two or three sentences.
            If the sections don't answer the question, say you couldn't find it in the help articles \
            and cite nothing. Don't guess, and don't mention features the sections don't describe.""";

    static final String CONTEXT_HEADER = "Help article sections:";
    static final String QUESTION_PREFIX = "Question: ";
    private static final Pattern SECTION_HEADER = Pattern.compile("^\\[(\\d+)] (.+)$", Pattern.MULTILINE);

    private SupportPrompt() {
    }

    public record Section(int number, String heading, String text) {
    }

    public record Parsed(List<Section> sections, String question) {
    }

    public static String format(List<Section> sections, String question) {
        var text = new StringBuilder(CONTEXT_HEADER).append("\n\n");
        for (Section s : sections) {
            text.append('[').append(s.number()).append("] ").append(s.heading()).append('\n')
                    .append(s.text().strip()).append("\n\n");
        }
        return text.append(QUESTION_PREFIX).append(question.strip()).toString();
    }

    public static Parsed parse(String text) {
        int q = text.lastIndexOf("\n" + QUESTION_PREFIX);
        String question;
        String context;
        if (q >= 0) {
            question = text.substring(q + 1 + QUESTION_PREFIX.length()).strip();
            context = text.substring(0, q);
        } else if (text.startsWith(QUESTION_PREFIX)) {
            return new Parsed(List.of(), text.substring(QUESTION_PREFIX.length()).strip());
        } else {
            return new Parsed(List.of(), text.strip());
        }
        var sections = new ArrayList<Section>();
        Matcher m = SECTION_HEADER.matcher(context);
        int number = -1;
        String heading = null;
        int bodyStart = 0;
        while (m.find()) {
            if (heading != null) {
                sections.add(new Section(number, heading, context.substring(bodyStart, m.start()).strip()));
            }
            number = Integer.parseInt(m.group(1));
            heading = m.group(2).strip();
            bodyStart = m.end();
        }
        if (heading != null) {
            sections.add(new Section(number, heading, context.substring(bodyStart).strip()));
        }
        return new Parsed(sections, question);
    }
}
