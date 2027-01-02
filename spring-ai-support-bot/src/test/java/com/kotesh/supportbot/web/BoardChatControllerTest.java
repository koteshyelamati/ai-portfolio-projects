package com.kotesh.supportbot.web;

import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.hasSize;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.jayway.jsonpath.JsonPath;
import com.kotesh.supportbot.board.InMemoryTaskBoard;
import com.kotesh.supportbot.board.TaskBoard.NewTask;
import org.assertj.core.api.Assertions;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.ResultActions;

/** The whole app with the offline models and an in-memory board. */
@SpringBootTest(properties = "support-bot.board.mode=memory")
@AutoConfigureMockMvc
class BoardChatControllerTest {

    @Autowired
    MockMvc mvc;

    @Autowired
    InMemoryTaskBoard board;

    @BeforeEach
    void emptyBoard() {
        board.clear();
    }

    private ResultActions chat(String question) throws Exception {
        return mvc.perform(post("/api/chat").contentType(MediaType.APPLICATION_JSON)
                .content("{\"question\": \"" + question.replace("\"", "\\\"") + "\"}"));
    }

    private ResultActions confirm(String id, String body) throws Exception {
        return mvc.perform(post("/api/actions/{id}/confirm", id).contentType(MediaType.APPLICATION_JSON).content(body));
    }

    @Test
    void createsAndListsTasks() throws Exception {
        chat("Add a task called \"Write release notes\" due 2027-01-10 with high priority")
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.mode").value("ACTION"))
                .andExpect(jsonPath("$.answer", containsString("Created task 1")))
                .andExpect(jsonPath("$.actions[0].tool").value("create_task"))
                .andExpect(jsonPath("$.actions[0].arguments.priority").value("HIGH"))
                .andExpect(jsonPath("$.actions[0].ok").value(true))
                .andExpect(jsonPath("$.pending").doesNotExist());
        chat("list my tasks")
                .andExpect(jsonPath("$.answer", containsString("There is 1 task:")))
                .andExpect(jsonPath("$.actions[0].result").value("1 task"));
    }

    @Test
    void aDeleteIsConfirmedThroughTheApi() throws Exception {
        board.create(new NewTask("Old report", null, null, null));
        String body = chat("delete task 1")
                .andExpect(jsonPath("$.pending.tool").value("delete_task"))
                .andExpect(jsonPath("$.pending.taskId").value(1))
                .andExpect(jsonPath("$.pending.title").value("Old report"))
                .andExpect(jsonPath("$.answer", containsString("once you confirm")))
                .andReturn().getResponse().getContentAsString();
        String id = JsonPath.read(body, "$.pending.id");
        Assertions.assertThat(board.list(null, false)).hasSize(1);

        confirm(id, "{\"approved\": true}")
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.deleted").value(true))
                .andExpect(jsonPath("$.message").value("Deleted task 1 \u201cOld report\u201d."));
        Assertions.assertThat(board.list(null, false)).isEmpty();

        confirm(id, "{\"approved\": true}")
                .andExpect(status().isNotFound())
                .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_PROBLEM_JSON))
                .andExpect(jsonPath("$.title").value("Action not found"))
                .andExpect(jsonPath("$.actionId").value(id));
    }

    @Test
    void aRejectedDeleteKeepsTheTask() throws Exception {
        board.create(new NewTask("Old report", null, null, null));
        String id = JsonPath.read(chat("delete task 1").andReturn().getResponse().getContentAsString(), "$.pending.id");
        confirm(id, "{\"approved\": false}").andExpect(jsonPath("$.deleted").value(false));
        Assertions.assertThat(board.list(null, false)).hasSize(1);
    }

    @Test
    void confirmNeedsAnAnswer() throws Exception {
        confirm("x", "{}")
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.errors.approved").value("must not be null"));
    }

    @Test
    void boardErrorsAreReportedNotThrown() throws Exception {
        chat("move task 42 to done")
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.answer").value("I couldn't do that: There is no task 42 on the board."))
                .andExpect(jsonPath("$.actions[0].ok").value(false));
    }

    @Test
    void questionsStillGoToTheArticles() throws Exception {
        chat("How do I delete a task?")
                .andExpect(jsonPath("$.mode").value("ANSWER"))
                .andExpect(jsonPath("$.grounded").value(true))
                .andExpect(jsonPath("$.actions", hasSize(0)));
        Assertions.assertThat(board.list(null, false)).isEmpty();
    }

    @Test
    void theArticleListSaysTheBoardIsConnected() throws Exception {
        mvc.perform(get("/api/articles")).andExpect(jsonPath("$.boardConnected").value(true));
    }
}
