package com.kotesh.supportbot.board;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.content;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.method;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.requestTo;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withResourceNotFound;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withStatus;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.kotesh.supportbot.board.TaskBoard.NewTask;
import com.kotesh.supportbot.board.TaskBoard.Priority;
import com.kotesh.supportbot.board.TaskBoard.Status;
import com.kotesh.supportbot.board.TaskBoard.TaskBoardException;
import com.kotesh.supportbot.board.TaskBoard.TaskNotFoundException;
import java.io.IOException;
import java.time.LocalDate;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.converter.json.Jackson2ObjectMapperBuilder;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.RestClient;

/** The HTTP calls and error mapping, against {@link MockRestServiceServer}. */
class RestTaskBoardTest {

    static final String TASK = """
            {"id": 3, "title": "Ship it", "description": null, "status": "IN_PROGRESS", "priority": "HIGH",
             "dueDate": "2027-01-10", "overdue": false, "createdAt": "2027-01-01T09:00:00Z",
             "updatedAt": "2027-01-02T09:00:00Z"}""";

    MockRestServiceServer server;
    RestTaskBoard board;

    @BeforeEach
    void setUp() {
        ObjectMapper mapper = Jackson2ObjectMapperBuilder.json().build();
        // A plain builder: its ObjectMapper writes dates as arrays unless the client says otherwise.
        RestClient.Builder builder = RestClient.builder().baseUrl("http://board.test");
        server = MockRestServiceServer.bindTo(builder).build();
        board = new RestTaskBoard(builder, mapper);
    }

    @Test
    void listsWithFilters() {
        server.expect(requestTo("http://board.test/api/tasks?status=IN_PROGRESS&overdue=true"))
                .andExpect(method(HttpMethod.GET))
                .andRespond(withSuccess("[" + TASK + "]", MediaType.APPLICATION_JSON));
        var tasks = board.list(Status.IN_PROGRESS, true);
        assertThat(tasks).singleElement().satisfies(t -> {
            assertThat(t.id()).isEqualTo(3);
            assertThat(t.priority()).isEqualTo(Priority.HIGH);
            assertThat(t.dueDate()).isEqualTo(LocalDate.of(2027, 1, 10));
        });
        server.verify();
    }

    @Test
    void listsEverythingWithoutParameters() {
        server.expect(requestTo("http://board.test/api/tasks")).andRespond(withSuccess("[]", MediaType.APPLICATION_JSON));
        assertThat(board.list(null, false)).isEmpty();
        server.verify();
    }

    @Test
    void createsWithAJsonBody() {
        server.expect(requestTo("http://board.test/api/tasks"))
                .andExpect(method(HttpMethod.POST))
                .andExpect(content().json("""
                        {"title": "Ship it", "priority": "HIGH", "dueDate": "2027-01-10"}"""))
                .andRespond(withStatus(HttpStatus.CREATED).contentType(MediaType.APPLICATION_JSON).body(TASK));
        assertThat(board.create(new NewTask("Ship it", null, Priority.HIGH, LocalDate.of(2027, 1, 10))).id()).isEqualTo(3);
        server.verify();
    }

    @Test
    void movesWithPatch() {
        server.expect(requestTo("http://board.test/api/tasks/3/status"))
                .andExpect(method(HttpMethod.PATCH))
                .andExpect(content().json("{\"status\": \"IN_PROGRESS\"}"))
                .andRespond(withSuccess(TASK, MediaType.APPLICATION_JSON));
        assertThat(board.move(3, Status.IN_PROGRESS).status()).isEqualTo(Status.IN_PROGRESS);
        server.verify();
    }

    @Test
    void deletes() {
        server.expect(requestTo("http://board.test/api/tasks/3")).andExpect(method(HttpMethod.DELETE))
                .andRespond(withStatus(HttpStatus.NO_CONTENT));
        board.delete(3);
        server.verify();
    }

    @Test
    void notFoundNamesTheTask() {
        server.expect(requestTo("http://board.test/api/tasks/42/status")).andRespond(withResourceNotFound());
        assertThatThrownBy(() -> board.move(42, Status.DONE))
                .isInstanceOfSatisfying(TaskNotFoundException.class, e -> assertThat(e.id()).isEqualTo(42));
    }

    @Test
    void validationErrorsCarryTheFieldMessages() {
        server.expect(requestTo("http://board.test/api/tasks")).andRespond(withStatus(HttpStatus.BAD_REQUEST)
                .contentType(MediaType.APPLICATION_PROBLEM_JSON)
                .body("""
                        {"title": "Invalid request", "status": 400, "detail": "Request validation failed",
                         "errors": {"title": "must not be blank"}}"""));
        assertThatThrownBy(() -> board.create(new NewTask("", null, null, null)))
                .isInstanceOf(TaskBoardException.class)
                .hasMessage("Request validation failed (title: must not be blank)");
    }

    @Test
    void aBodyThatIsNotAProblemGivesTheStatus() {
        server.expect(requestTo("http://board.test/api/tasks")).andRespond(withStatus(HttpStatus.BAD_GATEWAY).body("<html>"));
        assertThatThrownBy(() -> board.list(null, false)).isInstanceOf(TaskBoardException.class)
                .hasMessage("The task board answered HTTP 502.");
    }

    @Test
    void connectionFailuresAreBoardErrors() {
        server.expect(requestTo("http://board.test/api/tasks")).andRespond(request -> {
            throw new IOException("Connection refused");
        });
        assertThatThrownBy(() -> board.list(null, false)).isInstanceOf(TaskBoardException.class)
                .hasMessageContaining("can't be reached");
    }

    @Test
    void readsTheIdFromThePath() {
        assertThat(RestTaskBoard.idFrom("/api/tasks/7")).isEqualTo(7);
        assertThat(RestTaskBoard.idFrom("/api/tasks/7/status")).isEqualTo(7);
        assertThat(RestTaskBoard.idFrom("/api/tasks")).isNull();
        assertThat(RestTaskBoard.idFrom("/api/tasks/x")).isNull();
    }
}
