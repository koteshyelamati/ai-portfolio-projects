package com.kotesh.supportbot.ai;

import com.kotesh.supportbot.chat.SupportPrompt;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.messages.UserMessage;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.chat.model.ChatResponse;
import org.springframework.ai.chat.model.Generation;
import org.springframework.ai.chat.prompt.Prompt;

/**
 * An offline {@link ChatModel} that answers from the numbered sections in the prompt
 * ({@link SupportPrompt}) by picking the sentences that best match the question and citing
 * each one as {@code [n]}. It never writes anything that isn't in a section, and says
 * {@link #NO_ANSWER} when no sentence covers enough of the question.
 *
 * <p>A sentence scores the IDF weight of the question terms it contains (terms from its
 * section heading count for {@value #HEADING_SHARE} of their weight), divided by the weight
 * of all the question's terms.
 */
public class ExtractiveChatModel implements ChatModel {

    public static final String NO_ANSWER =
            "I couldn't find that in the help articles. Try rephrasing the question, or contact the team that runs the board.";

    static final double HEADING_SHARE = 0.5;
    private static final Pattern SENTENCE_END = Pattern.compile("(?<=[.!?])\\s+(?=[A-Z\"(])");

    private final double minCoverage;
    private final int maxSentences;

    public ExtractiveChatModel(double minCoverage, int maxSentences) {
        this.minCoverage = minCoverage;
        this.maxSentences = maxSentences;
    }

    @Override
    public ChatResponse call(Prompt prompt) {
        UserMessage user = prompt.getUserMessage();
        String answer = answer(user == null ? "" : user.getText());
        return new ChatResponse(List.of(new Generation(new AssistantMessage(answer))));
    }

    String answer(String userText) {
        SupportPrompt.Parsed parsed = SupportPrompt.parse(userText);
        Set<String> question = new LinkedHashSet<>(TextFeatures.terms(parsed.question()));
        if (question.isEmpty() || parsed.sections().isEmpty()) {
            return NO_ANSWER;
        }

        var candidates = new ArrayList<Candidate>();
        for (SupportPrompt.Section section : parsed.sections()) {
            Set<String> heading = new HashSet<>(TextFeatures.terms(section.heading()));
            String[] sentences = SENTENCE_END.split(section.text().replaceAll("\\s+", " ").strip());
            for (int i = 0; i < sentences.length; i++) {
                if (!sentences[i].isBlank()) {
                    candidates.add(new Candidate(section.number(), i, sentences[i].strip(),
                            new HashSet<>(TextFeatures.terms(sentences[i])), heading));
                }
            }
        }
        Map<String, Double> weight = idf(question, candidates);
        double total = question.stream().mapToDouble(weight::get).sum();
        for (Candidate c : candidates) {
            double score = 0;
            for (String term : question) {
                if (c.terms.contains(term)) {
                    score += weight.get(term);
                } else if (c.heading.contains(term)) {
                    score += HEADING_SHARE * weight.get(term);
                }
            }
            c.score = score / total;
        }

        // Best sentences first; earlier sections win ties because retrieval ranked them higher.
        candidates.sort(Comparator.comparingDouble((Candidate c) -> -c.score)
                .thenComparingInt(c -> c.section).thenComparingInt(c -> c.position));
        Candidate best = candidates.getFirst();
        if (best.score < minCoverage) {
            return NO_ANSWER;
        }
        var chosen = new ArrayList<Candidate>();
        chosen.add(best);
        for (Candidate c : candidates.subList(1, candidates.size())) {
            if (chosen.size() >= maxSentences) {
                break;
            }
            // A second sentence must be nearly as good, or carry on from the best one.
            boolean strong = c.score >= 0.75 * best.score;
            boolean follows = c.section == best.section && c.position == best.position + 1 && c.score > 0;
            if (strong || follows) {
                chosen.add(c);
            }
        }
        chosen.sort(Comparator.comparingInt((Candidate c) -> c.section).thenComparingInt(c -> c.position));

        var answer = new StringBuilder();
        for (Candidate c : chosen) {
            if (!answer.isEmpty()) {
                answer.append(' ');
            }
            String sentence = c.text;
            String end = sentence.matches(".*[.!?]$") ? sentence.substring(sentence.length() - 1) : ".";
            String body = sentence.matches(".*[.!?]$") ? sentence.substring(0, sentence.length() - 1) : sentence;
            answer.append(body).append(" [").append(c.section).append(']').append(end);
        }
        return answer.toString();
    }

    /**
     * Question terms weighted by how rare they are among the candidate sentences. A term no
     * sentence contains gets the weight of the rarest term that does: it still counts against
     * coverage (so "export to Excel" isn't answered from a sentence about tasks), but a
     * generic word such as "cause" doesn't outweigh everything the sentence does match.
     */
    private static Map<String, Double> idf(Set<String> question, List<Candidate> candidates) {
        var weight = new HashMap<String, Double>();
        int n = Math.max(1, candidates.size());
        double rarest = 0;
        for (String term : question) {
            long df = candidates.stream().filter(c -> c.terms.contains(term) || c.heading.contains(term)).count();
            if (df > 0) {
                double w = Math.log(1.0 + (double) n / (1 + df)) + 0.1;
                weight.put(term, w);
                rarest = Math.max(rarest, w);
            }
        }
        double unseen = rarest > 0 ? rarest : Math.log(1.0 + n) + 0.1;
        for (String term : question) {
            weight.putIfAbsent(term, unseen);
        }
        return weight;
    }

    private static final class Candidate {
        final int section;
        final int position;
        final String text;
        final Set<String> terms;
        final Set<String> heading;
        double score;

        Candidate(int section, int position, String text, Set<String> terms, Set<String> heading) {
            this.section = section;
            this.position = position;
            this.text = text;
            this.terms = terms;
            this.heading = heading;
        }
    }
}
