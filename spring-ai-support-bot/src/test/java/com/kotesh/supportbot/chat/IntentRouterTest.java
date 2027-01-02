package com.kotesh.supportbot.chat;

import static org.assertj.core.api.Assertions.assertThat;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.kotesh.supportbot.chat.IntentRouter.Intent;
import java.nio.charset.StandardCharsets;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.core.io.ClassPathResource;

class IntentRouterTest {

    @ParameterizedTest
    @ValueSource(strings = {
            "show overdue tasks",
            "List my tasks",
            "Please list the tasks in progress",
            "Can you delete task 4?",
            "could you, please, move task 3 to done",
            "move #3 to done",
            "Mark task 7 as done.",
            "start task 2",
            "Add a task called \"Write release notes\" due 2027-01-10",
            "create a new task: Update the runbook",
            "Delete task 12",
            "Which tasks are overdue?",
            "What tasks are in progress?",
            "what's on the board",
            "what tasks are due this week",
    })
    void commands(String message) {
        assertThat(IntentRouter.route(message)).isEqualTo(Intent.ACTION);
    }

    @ParameterizedTest
    @ValueSource(strings = {
            "How do I delete a task?",
            "Can I restore a task after deleting it?",
            "What does overdue mean?",
            "What happens to overdue tasks when they are done?",
            "Which tasks count as overdue?",
            "Why can't I move a task two columns?",
            "Show me how to export",
            "delete",
            "The board shows a network error banner",
            "What is the weather in Paris tomorrow?",
    })
    void questions(String message) {
        assertThat(IntentRouter.route(message)).isEqualTo(Intent.ANSWER);
    }

    /** None of the eval's article questions may be taken for a command. */
    @Test
    void everyEvalQuestionGoesToTheArticles() throws Exception {
        var mapper = new ObjectMapper();
        String text = new ClassPathResource("eval/questions.jsonl").getContentAsString(StandardCharsets.UTF_8);
        for (String line : text.split("\n")) {
            if (!line.isBlank()) {
                String q = mapper.readTree(line).get("question").asText();
                assertThat(IntentRouter.route(q)).as(q).isEqualTo(Intent.ANSWER);
            }
        }
    }
}
