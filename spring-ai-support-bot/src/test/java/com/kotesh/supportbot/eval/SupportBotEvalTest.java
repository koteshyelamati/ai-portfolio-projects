package com.kotesh.supportbot.eval;

import static org.assertj.core.api.Assertions.assertThat;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.kotesh.supportbot.chat.SupportService;
import com.kotesh.supportbot.chat.SupportService.Answer;
import com.kotesh.supportbot.chat.SupportService.Citation;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.core.io.ClassPathResource;

/**
 * Runs every question in {@code eval/questions.jsonl} through the full service (retrieval,
 * prompt, offline model, citation check) and scores it:
 *
 * <ul>
 *   <li>answerable questions: hit@1 and hit@3 (the expected section among the first k
 *       retrieved), MRR, and <em>correct</em> = grounded, cites the expected section and
 *       contains the expected phrase;</li>
 *   <li>questions the articles can't answer ({@code "expect": null}): the answer must not be
 *       grounded.</li>
 * </ul>
 *
 * Writes {@code target/eval-report.md} and fails below the thresholds, so a change to the
 * articles, splitter, embedding or answer model that makes things worse fails the build.
 */
@SpringBootTest
class SupportBotEvalTest {

    static final double MIN_HIT_AT_3 = 1.0;
    static final double MIN_MRR = 0.95;
    static final double MIN_CORRECT = 0.95;
    /** One miss allowed: "How do I change my password?" is answered from the RDS password sentence. */
    static final double MIN_REFUSALS = 0.8;

    record Case(String question, String expect, String contains) {
    }

    record Result(Case c, Answer answer, int rank, boolean correct) {
    }

    @Autowired
    SupportService service;

    @Test
    void offlineModelsMeetTheThresholds() throws IOException {
        List<Case> cases = load();
        var answerable = new ArrayList<Result>();
        var unanswerable = new ArrayList<Result>();
        for (Case c : cases) {
            Answer answer = service.answer(c.question(), List.of());
            if (c.expect() == null) {
                unanswerable.add(new Result(c, answer, 0, !answer.grounded()));
                continue;
            }
            int rank = rank(answer.retrieved(), c.expect());
            boolean cites = answer.citations().stream().anyMatch(x -> key(x).equals(c.expect()));
            boolean contains = answer.answer().toLowerCase(Locale.ROOT).contains(c.contains().toLowerCase(Locale.ROOT));
            answerable.add(new Result(c, answer, rank, answer.grounded() && cites && contains));
        }

        double hit1 = share(answerable, r -> r.rank() == 1);
        double hit3 = share(answerable, r -> r.rank() >= 1 && r.rank() <= 3);
        double mrr = answerable.stream().mapToDouble(r -> r.rank() == 0 ? 0 : 1.0 / r.rank()).average().orElse(0);
        double correct = share(answerable, Result::correct);
        double refusals = share(unanswerable, Result::correct);
        writeReport(answerable, unanswerable, hit1, hit3, mrr, correct, refusals);

        assertThat(answerable).hasSizeGreaterThanOrEqualTo(25);
        assertThat(unanswerable).hasSizeGreaterThanOrEqualTo(5);
        assertThat(hit3).as("hit@3").isGreaterThanOrEqualTo(MIN_HIT_AT_3);
        assertThat(mrr).as("MRR").isGreaterThanOrEqualTo(MIN_MRR);
        assertThat(correct).as("correct answers").isGreaterThanOrEqualTo(MIN_CORRECT);
        assertThat(refusals).as("refusals").isGreaterThanOrEqualTo(MIN_REFUSALS);
    }

    private static int rank(List<Citation> retrieved, String expect) {
        for (Citation c : retrieved) {
            if (key(c).equals(expect)) {
                return c.number();
            }
        }
        return 0;
    }

    private static String key(Citation c) {
        return c.source() + "#" + c.anchor();
    }

    private static double share(List<Result> results, java.util.function.Predicate<Result> test) {
        return results.isEmpty() ? 0 : (double) results.stream().filter(test).count() / results.size();
    }

    private static List<Case> load() throws IOException {
        var mapper = new ObjectMapper();
        var cases = new ArrayList<Case>();
        String text = new ClassPathResource("eval/questions.jsonl").getContentAsString(StandardCharsets.UTF_8);
        for (String line : text.split("\n")) {
            if (line.isBlank()) {
                continue;
            }
            JsonNode node = mapper.readTree(line);
            cases.add(new Case(node.get("question").asText(),
                    node.get("expect").isNull() ? null : node.get("expect").asText(),
                    node.has("contains") ? node.get("contains").asText() : null));
        }
        return cases;
    }

    private static void writeReport(List<Result> answerable, List<Result> unanswerable, double hit1, double hit3,
                                    double mrr, double correct, double refusals) throws IOException {
        var md = new StringBuilder("# Support bot eval (offline models)\n\n");
        md.append(String.format(Locale.ROOT, "| Metric | Value |%n|---|---|%n"));
        md.append(String.format(Locale.ROOT, "| Answerable questions | %d |%n", answerable.size()));
        md.append(String.format(Locale.ROOT, "| hit@1 | %.2f |%n| hit@3 | %.2f |%n| MRR | %.2f |%n", hit1, hit3, mrr));
        md.append(String.format(Locale.ROOT, "| Correct answers | %.2f |%n", correct));
        md.append(String.format(Locale.ROOT, "| Refusals (%d unanswerable) | %.2f |%n%n", unanswerable.size(), refusals));
        md.append("| Question | Expected | Rank | Top score | OK | Answer |\n|---|---|---|---|---|---|\n");
        for (Result r : answerable) {
            md.append(row(r.c().question(), r.c().expect(), String.valueOf(r.rank()), r));
        }
        for (Result r : unanswerable) {
            md.append(row(r.c().question(), "(refuse)", "-", r));
        }
        Path out = Path.of("target", "eval-report.md");
        Files.createDirectories(out.getParent());
        Files.writeString(out, md.toString());
        System.out.println(md);
    }

    private static String row(String q, String expect, String rank, Result r) {
        List<Citation> retrieved = r.answer().retrieved();
        String top = retrieved.isEmpty() ? "-"
                : String.format(Locale.ROOT, "%.2f (%s)", retrieved.getFirst().score(), key(retrieved.getFirst()));
        return "| " + q + " | " + expect + " | " + rank + " | " + top + " | " + (r.correct() ? "✅" : "❌") + " | "
                + r.answer().answer().replace("|", "\\|").replace("\n", " ") + " |\n";
    }
}
