package com.kotesh.supportbot.chat;

import com.kotesh.supportbot.ai.TextFeatures;
import com.kotesh.supportbot.config.SupportBotProperties;
import com.kotesh.supportbot.knowledge.MarkdownSectionSplitter;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.springframework.ai.chat.client.ChatClient;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.messages.Message;
import org.springframework.ai.chat.messages.UserMessage;
import org.springframework.ai.document.Document;
import org.springframework.ai.vectorstore.SearchRequest;
import org.springframework.ai.vectorstore.VectorStore;
import org.springframework.stereotype.Service;

/**
 * Retrieval-augmented answers: find the help sections closest to the question, number them
 * in the prompt, ask the model, and keep only the citations that point at a section it was
 * given. An answer without a valid citation is reported as not grounded.
 */
@Service
public class SupportService {

    public static final String NOTHING_FOUND =
            "I couldn't find anything about that in the help articles. Try rephrasing the question, "
                    + "or contact the team that runs the board.";

    private static final Pattern CITATION = Pattern.compile("\\s*\\[(\\d+)]");
    private static final Pattern WORD = Pattern.compile("[a-z]+");
    /** Words that make a question lean on the one before it ("and can I undo it?"). */
    private static final Set<String> FOLLOW_UP_WORDS = Set.of("it", "that", "this", "they", "them", "those", "one");
    /** A question with at most this many content terms is short enough to lean on the last one. */
    private static final int SHORT_QUESTION_TERMS = 2;

    public enum Role { USER, ASSISTANT }

    public record Turn(Role role, String content) {
    }

    public record Citation(int number, String source, String title, String section, String anchor, double score) {
    }

    public record Answer(String answer, boolean grounded, List<Citation> citations, List<Citation> retrieved) {
    }

    private final ChatClient chatClient;
    private final VectorStore vectorStore;
    private final SupportBotProperties properties;

    public SupportService(ChatClient chatClient, VectorStore vectorStore, SupportBotProperties properties) {
        this.chatClient = chatClient;
        this.vectorStore = vectorStore;
        this.properties = properties;
    }

    public Answer answer(String question, List<Turn> history) {
        List<Document> documents = search(searchQuery(question, history));
        List<Citation> retrieved = citations(documents);
        if (documents.isEmpty()) {
            return new Answer(NOTHING_FOUND, false, List.of(), List.of());
        }
        var sections = new ArrayList<SupportPrompt.Section>();
        for (int i = 0; i < documents.size(); i++) {
            Document d = documents.get(i);
            sections.add(new SupportPrompt.Section(i + 1, heading(d), body(d)));
        }
        String reply = chatClient.prompt()
                .system(SupportPrompt.SYSTEM)
                .messages(messages(history))
                .user(SupportPrompt.format(sections, question))
                .call()
                .content();
        return withCitations(reply == null ? "" : reply.strip(), retrieved);
    }

    /** The sections the vector store returns for a query, best first. */
    public List<Citation> retrieve(String query) {
        return citations(search(query));
    }

    /**
     * The text to search with. A short question or one with a pronoun ("what about done
     * ones?", "can I undo it?") is searched together with the user's previous question, so the
     * follow-up finds the same topic; the model still sees the question as asked.
     */
    static String searchQuery(String question, List<Turn> history) {
        String previous = null;
        for (int i = history.size() - 1; i >= 0; i--) {
            if (history.get(i).role() == Role.USER) {
                previous = history.get(i).content();
                break;
            }
        }
        if (previous == null) {
            return question;
        }
        boolean pronoun = false;
        Matcher words = WORD.matcher(question.toLowerCase(Locale.ROOT));
        while (words.find()) {
            pronoun |= FOLLOW_UP_WORDS.contains(words.group());
        }
        boolean shortQuestion = TextFeatures.terms(question).size() <= SHORT_QUESTION_TERMS;
        return pronoun || shortQuestion ? previous.strip() + " " + question.strip() : question;
    }

    /**
     * Keeps the [n] markers that name a section the model was given, in order of first use,
     * and removes the rest from the text, so every citation left can be shown as a link.
     */
    static Answer withCitations(String reply, List<Citation> retrieved) {
        var used = new LinkedHashSet<Integer>();
        var text = new StringBuilder();
        Matcher m = CITATION.matcher(reply);
        while (m.find()) {
            int n = Integer.parseInt(m.group(1));
            boolean valid = n >= 1 && n <= retrieved.size();
            if (valid) {
                used.add(n);
            }
            m.appendReplacement(text, valid ? Matcher.quoteReplacement(m.group()) : "");
        }
        m.appendTail(text);
        List<Citation> cited = used.stream().map(n -> retrieved.get(n - 1)).toList();
        String answer = text.toString().strip();
        if (answer.isEmpty()) {
            answer = NOTHING_FOUND;
        }
        return new Answer(answer, !cited.isEmpty(), cited, retrieved);
    }

    private List<Document> search(String query) {
        List<Document> documents = vectorStore.similaritySearch(SearchRequest.builder()
                .query(query)
                .topK(properties.topK())
                .similarityThreshold(properties.similarityThreshold())
                .build());
        return documents == null ? List.of() : documents;
    }

    private static List<Citation> citations(List<Document> documents) {
        var citations = new ArrayList<Citation>();
        for (int i = 0; i < documents.size(); i++) {
            Document d = documents.get(i);
            citations.add(new Citation(i + 1,
                    (String) d.getMetadata().get(MarkdownSectionSplitter.SOURCE),
                    (String) d.getMetadata().get(MarkdownSectionSplitter.TITLE),
                    (String) d.getMetadata().get(MarkdownSectionSplitter.SECTION),
                    (String) d.getMetadata().get(MarkdownSectionSplitter.ANCHOR),
                    d.getScore() == null ? 0.0 : d.getScore()));
        }
        return citations;
    }

    private static String heading(Document d) {
        return d.getMetadata().get(MarkdownSectionSplitter.TITLE) + " — " + d.getMetadata().get(MarkdownSectionSplitter.SECTION);
    }

    /** The section text without the "Title — Section" line the splitter put first. */
    private static String body(Document d) {
        String text = d.getText();
        int blank = text.indexOf("\n\n");
        return blank >= 0 ? text.substring(blank + 2) : text;
    }

    private static List<Message> messages(List<Turn> history) {
        var messages = new ArrayList<Message>();
        for (Turn turn : history) {
            messages.add(turn.role() == Role.USER ? new UserMessage(turn.content()) : new AssistantMessage(turn.content()));
        }
        return messages;
    }
}
