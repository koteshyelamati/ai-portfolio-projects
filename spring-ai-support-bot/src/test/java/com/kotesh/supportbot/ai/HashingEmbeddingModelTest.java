package com.kotesh.supportbot.ai;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.ai.document.Document;
import org.springframework.ai.embedding.EmbeddingRequest;
import org.springframework.ai.embedding.EmbeddingResponse;

class HashingEmbeddingModelTest {

    private static double cosine(float[] a, float[] b) {
        double dot = 0;
        for (int i = 0; i < a.length; i++) {
            dot += a[i] * b[i];
        }
        return dot;
    }

    private static double norm(float[] v) {
        return Math.sqrt(cosine(v, v));
    }

    @Test
    void vectorsAreUnitLengthAndDeterministic() {
        var model = new HashingEmbeddingModel(256);
        float[] v = model.embed("Delete a task from the board");

        assertThat(v).hasSize(256);
        assertThat(norm(v)).isCloseTo(1.0, org.assertj.core.data.Offset.offset(1e-5));
        assertThat(new HashingEmbeddingModel(256).embed("Delete a task from the board")).isEqualTo(v);
        assertThat(model.dimensions()).isEqualTo(256);
    }

    @Test
    void sharedWordsMeanHigherSimilarity() {
        var model = new HashingEmbeddingModel(512);
        float[] query = model.embed("how do I delete a task");

        assertThat(cosine(query, model.embed("Deleting a task is permanent")))
                .isGreaterThan(cosine(query, model.embed("Backups are kept for seven days")));
    }

    @Test
    void fitDownWeightsWordsInEveryText() {
        var model = new HashingEmbeddingModel(512);
        List<String> corpus = List.of("task title limits", "task due dates", "task backups restore");
        model.fit(corpus);
        float[] query = model.embed("task restore");

        // "task" is in every text, so the one that also has "restore" wins by a wide margin.
        assertThat(cosine(query, model.embed(corpus.get(2)))).isGreaterThan(0.5);
        assertThat(cosine(query, model.embed(corpus.get(0)))).isLessThan(0.2);
    }

    @Test
    void afterFitUnknownWordsAreIgnoredAndATextOfOnlyUnknownWordsMatchesNothing() {
        var model = new HashingEmbeddingModel(256);
        model.fit(List.of("delete a task", "due dates"));

        assertThat(model.embed("delete task weather")).isEqualTo(model.embed("delete task"));
        float[] unknown = model.embed("weather in Paris");
        assertThat(norm(unknown)).isCloseTo(1.0, org.assertj.core.data.Offset.offset(1e-6));
        assertThat(cosine(unknown, model.embed("delete a task"))).isZero();
        assertThat(cosine(unknown, model.embed("due dates"))).isZero();
    }

    @Test
    void documentHeadingCountsTwice() {
        var model = new HashingEmbeddingModel(512);
        var doc = new Document("T — Backups\n\nRDS keeps them.", Map.of("section", "Backups"));

        assertThat(model.embed(doc)).isEqualTo(model.embed("T — Backups\n\nRDS keeps them.\nBackups"));
    }

    @Test
    void callEmbedsEveryInputInOrder() {
        var model = new HashingEmbeddingModel(128);
        EmbeddingResponse response = model.call(new EmbeddingRequest(List.of("one", "two"), null));

        assertThat(response.getResults()).hasSize(2);
        assertThat(response.getResults().get(1).getIndex()).isEqualTo(1);
        assertThat(response.getResults().get(1).getOutput()).isEqualTo(model.embed("two"));
    }

    @Test
    void featuresIncludeWordPairs() {
        assertThat(HashingEmbeddingModel.features("due date due date"))
                .containsEntry("du", 2).containsEntry("dat", 2).containsEntry("du dat", 2).containsEntry("dat du", 1);
    }
}
