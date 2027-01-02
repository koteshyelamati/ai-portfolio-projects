package com.kotesh.supportbot.web;

import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.greaterThan;
import static org.hamcrest.Matchers.hasSize;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

/** The whole app with the offline models and the bundled articles. */
@SpringBootTest
@AutoConfigureMockMvc
class ChatControllerTest {

    @Autowired
    MockMvc mvc;

    private org.springframework.test.web.servlet.ResultActions chat(String json) throws Exception {
        return mvc.perform(post("/api/chat").contentType(MediaType.APPLICATION_JSON).content(json));
    }

    @Test
    void answersWithCitations() throws Exception {
        chat("{\"question\": \"Can I restore a task after deleting it?\"}")
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.mode").value("ANSWER"))
                .andExpect(jsonPath("$.grounded").value(true))
                .andExpect(jsonPath("$.answer", containsString("cannot be restored")))
                .andExpect(jsonPath("$.citations[0].source").value("tasks-and-statuses.md"))
                .andExpect(jsonPath("$.citations[0].section").value("Delete a task"))
                .andExpect(jsonPath("$.citations[0].anchor").value("delete-a-task"))
                .andExpect(jsonPath("$.retrieved", hasSize(greaterThan(0))));
    }

    @Test
    void aFollowUpUsesThePreviousQuestion() throws Exception {
        chat("""
                {"question": "Can I undo it?",
                 "history": [{"role": "USER", "content": "How do I delete a task?"},
                             {"role": "ASSISTANT", "content": "Choose Delete on a card and confirm [1]."}]}
                """)
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.grounded").value(true))
                .andExpect(jsonPath("$.answer", containsString("no trash or undo")));
    }

    @Test
    void saysSoWhenTheArticlesDontCoverIt() throws Exception {
        chat("{\"question\": \"What is the weather in Paris tomorrow?\"}")
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.grounded").value(false))
                .andExpect(jsonPath("$.citations", hasSize(0)));
    }

    @Test
    void rejectsABlankOrOverlongQuestion() throws Exception {
        chat("{\"question\": \"  \"}")
                .andExpect(status().isBadRequest())
                .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_PROBLEM_JSON))
                .andExpect(jsonPath("$.title").value("Invalid request"))
                .andExpect(jsonPath("$.errors.question").value("must not be blank"));
        chat("{\"question\": \"" + "a".repeat(501) + "\"}")
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.errors.question", containsString("size must be between")));
    }

    @Test
    void rejectsBadHistory() throws Exception {
        chat("{\"question\": \"hi\", \"history\": [{\"role\": \"USER\", \"content\": \"\"}]}")
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.errors['history[0].content']").value("must not be blank"));
        chat("{\"question\": \"hi\", \"history\": [{\"role\": \"SYSTEM\", \"content\": \"x\"}]}")
                .andExpect(status().isBadRequest());
        String turn = "{\"role\": \"USER\", \"content\": \"x\"}";
        chat("{\"question\": \"hi\", \"history\": [" + String.join(",", java.util.Collections.nCopies(11, turn)) + "]}")
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.errors.history").exists());
    }

    @Test
    void withoutABoardCommandsAreExplained() throws Exception {
        chat("{\"question\": \"delete task 4\"}")
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.mode").value("ACTION"))
                .andExpect(jsonPath("$.answer").value(com.kotesh.supportbot.chat.ChatService.NO_BOARD))
                .andExpect(jsonPath("$.actions", hasSize(0)));
        mvc.perform(post("/api/actions/abc/confirm").contentType(MediaType.APPLICATION_JSON).content("{\"approved\": true}"))
                .andExpect(status().isNotFound());
        mvc.perform(get("/api/articles")).andExpect(jsonPath("$.boardConnected").value(false));
    }

    @Test
    void rejectsMalformedJson() throws Exception {
        chat("{\"question\": ").andExpect(status().isBadRequest());
    }

    @Test
    void listsTheArticles() throws Exception {
        mvc.perform(get("/api/articles"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.articles", hasSize(6)))
                .andExpect(jsonPath("$.sections", greaterThan(20)))
                .andExpect(jsonPath("$.articles[0].source").value("api-reference.md"))
                .andExpect(jsonPath("$.articles[0].title").value("Using the REST API"));
    }

    @Test
    void healthIsUp() throws Exception {
        mvc.perform(get("/actuator/health")).andExpect(status().isOk()).andExpect(jsonPath("$.status").value("UP"));
    }
}
