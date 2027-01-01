package com.kotesh.supportbot.ai;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

class TextFeaturesTest {

    @Test
    void dropsStopWordsAndPunctuation() {
        assertThat(TextFeatures.terms("How do I delete a task?")).containsExactly("delet", "task");
    }

    @Test
    void wordFormsMeetAtTheSameStem() {
        assertThat(TextFeatures.stem("tasks")).isEqualTo(TextFeatures.stem("task"));
        assertThat(TextFeatures.stem("deleting")).isEqualTo(TextFeatures.stem("delete"));
        assertThat(TextFeatures.stem("deleted")).isEqualTo(TextFeatures.stem("delete"));
        assertThat(TextFeatures.stem("priorities")).isEqualTo(TextFeatures.stem("priority"));
        assertThat(TextFeatures.stem("statuses")).isEqualTo(TextFeatures.stem("status"));
        assertThat(TextFeatures.stem("using")).isEqualTo(TextFeatures.stem("use"));
        assertThat(TextFeatures.stem("moved")).isEqualTo(TextFeatures.stem("move"));
    }

    @Test
    void keepsNumbersAndShortWords() {
        assertThat(TextFeatures.terms("A 409 on PUT /api/tasks")).containsExactly("409", "put", "api", "task");
        assertThat(TextFeatures.stem("class")).isEqualTo("class");
        assertThat(TextFeatures.stem("status")).isEqualTo("status");
    }
}
