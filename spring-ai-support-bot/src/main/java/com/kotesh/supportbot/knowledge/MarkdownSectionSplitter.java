package com.kotesh.supportbot.knowledge;

import java.nio.charset.StandardCharsets;
import java.text.Normalizer;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import org.springframework.ai.document.Document;

/**
 * Cuts a help article into one {@link Document} per {@code ##} section.
 *
 * <p>The article title is the first {@code #} heading (or the file name). Text before the
 * first section becomes an "Overview" section. A section longer than {@code maxChars} is
 * split at paragraph boundaries into parts. Each document's text starts with
 * "Title — Section" so the heading takes part in retrieval, and its id is a name-based UUID
 * of source and anchor, so re-ingesting an article replaces its sections instead of adding
 * copies.
 */
public class MarkdownSectionSplitter {

    public static final String SOURCE = "source";
    public static final String TITLE = "title";
    public static final String SECTION = "section";
    public static final String ANCHOR = "anchor";

    private final int maxChars;

    public MarkdownSectionSplitter(int maxChars) {
        if (maxChars < 200) {
            throw new IllegalArgumentException("maxChars must be at least 200");
        }
        this.maxChars = maxChars;
    }

    public List<Document> split(String source, String markdown) {
        String title = null;
        var sections = new LinkedHashMap<String, StringBuilder>();
        String current = "Overview";
        for (String line : markdown.replace("\r\n", "\n").split("\n", -1)) {
            if (line.startsWith("# ") && title == null) {
                title = line.substring(2).strip();
            } else if (line.startsWith("## ")) {
                current = line.substring(3).strip();
                sections.putIfAbsent(current, new StringBuilder());
            } else {
                sections.computeIfAbsent(current, k -> new StringBuilder()).append(line).append('\n');
            }
        }
        if (title == null) {
            title = source.replaceFirst("\\.md$", "").replace('-', ' ');
        }

        var documents = new ArrayList<Document>();
        for (Map.Entry<String, StringBuilder> entry : sections.entrySet()) {
            List<String> parts = chunk(entry.getValue().toString());
            for (int i = 0; i < parts.size(); i++) {
                String section = parts.size() == 1 ? entry.getKey() : entry.getKey() + " (part " + (i + 1) + ")";
                String anchor = slug(entry.getKey()) + (parts.size() == 1 ? "" : "-" + (i + 1));
                documents.add(Document.builder()
                        .id(UUID.nameUUIDFromBytes((source + "#" + anchor).getBytes(StandardCharsets.UTF_8)).toString())
                        .text(title + " — " + section + "\n\n" + parts.get(i))
                        .metadata(Map.of(SOURCE, source, TITLE, title, SECTION, section, ANCHOR, anchor))
                        .build());
            }
        }
        return documents;
    }

    /** Paragraphs (blank-line separated, lines joined) packed into chunks of at most maxChars. */
    private List<String> chunk(String body) {
        var chunks = new ArrayList<String>();
        var chunk = new StringBuilder();
        for (String paragraph : body.strip().split("\n\\s*\n")) {
            String text = paragraph.strip().replaceAll("\\s*\n\\s*", " ");
            if (text.isEmpty()) {
                continue;
            }
            if (!chunk.isEmpty() && chunk.length() + 2 + text.length() > maxChars) {
                chunks.add(chunk.toString());
                chunk.setLength(0);
            }
            if (!chunk.isEmpty()) {
                chunk.append("\n\n");
            }
            chunk.append(text);
        }
        if (!chunk.isEmpty()) {
            chunks.add(chunk.toString());
        }
        return chunks;
    }

    static String slug(String heading) {
        String ascii = Normalizer.normalize(heading, Normalizer.Form.NFKD).replaceAll("\\p{M}", "");
        return ascii.toLowerCase(Locale.ROOT).replaceAll("[^a-z0-9]+", "-").replaceAll("(^-|-$)", "");
    }
}
