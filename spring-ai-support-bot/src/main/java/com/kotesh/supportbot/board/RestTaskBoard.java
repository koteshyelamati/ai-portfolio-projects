package com.kotesh.supportbot.board;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import java.util.StringJoiner;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.http.HttpStatus;
import org.springframework.http.client.ClientHttpResponse;
import org.springframework.web.client.ResourceAccessException;
import org.springframework.web.client.RestClient;

/**
 * {@link TaskBoard} over the springboot-angular-tasks REST API with Spring's {@link RestClient}.
 * A 404 becomes {@link TaskNotFoundException}; other 4xx/5xx answers and connection failures
 * become {@link TaskBoardException} with the board's own message (the RFC 7807 {@code detail},
 * plus the {@code errors} map for validation failures), so the model can tell the user what
 * went wrong.
 */
public class RestTaskBoard implements TaskBoard {

    private static final ParameterizedTypeReference<List<Task>> TASKS = new ParameterizedTypeReference<>() {
    };

    private final RestClient http;
    private final ObjectMapper mapper;

    /** @param builder a builder whose base URL is the board, e.g. {@code http://localhost:8080} */
    public RestTaskBoard(RestClient.Builder builder, ObjectMapper mapper) {
        this.mapper = mapper;
        this.http = builder.defaultStatusHandler(status -> status.isError(), (request, response) -> {
            throw error(response, idFrom(request.getURI().getPath()));
        }).build();
    }

    @Override
    public List<Task> list(Status status, boolean overdueOnly) {
        return call(() -> http.get()
                .uri(u -> {
                    u.path("/api/tasks");
                    if (status != null) {
                        u.queryParam("status", status.name());
                    }
                    if (overdueOnly) {
                        u.queryParam("overdue", true);
                    }
                    return u.build();
                })
                .retrieve()
                .body(TASKS));
    }

    @Override
    public Task get(long id) {
        return call(() -> http.get().uri("/api/tasks/{id}", id).retrieve().body(Task.class));
    }

    @Override
    public Task create(NewTask task) {
        return call(() -> http.post().uri("/api/tasks").body(task).retrieve().body(Task.class));
    }

    @Override
    public Task move(long id, Status status) {
        return call(() -> http.patch().uri("/api/tasks/{id}/status", id).body(Map.of("status", status))
                .retrieve().body(Task.class));
    }

    @Override
    public void delete(long id) {
        call(() -> http.delete().uri("/api/tasks/{id}", id).retrieve().toBodilessEntity());
    }

    private static <T> T call(java.util.function.Supplier<T> request) {
        try {
            return request.get();
        } catch (ResourceAccessException e) {
            throw new TaskBoardException("The task board can't be reached right now.", e);
        }
    }

    private RuntimeException error(ClientHttpResponse response, Long id) throws IOException {
        if (response.getStatusCode().value() == HttpStatus.NOT_FOUND.value() && id != null) {
            return new TaskNotFoundException(id);
        }
        String body = new String(response.getBody().readAllBytes(), StandardCharsets.UTF_8);
        return new TaskBoardException(message(response.getStatusCode().value(), body), null);
    }

    /** "detail (field: message, ...)" from a problem detail, or the status when the body isn't one. */
    String message(int status, String body) {
        try {
            JsonNode node = mapper.readTree(body);
            if (node != null && node.hasNonNull("detail")) {
                String detail = node.get("detail").asText();
                JsonNode errors = node.get("errors");
                if (errors != null && errors.isObject() && !errors.isEmpty()) {
                    var fields = new StringJoiner(", ", " (", ")");
                    for (Iterator<Map.Entry<String, JsonNode>> it = errors.fields(); it.hasNext(); ) {
                        var e = it.next();
                        fields.add(e.getKey() + ": " + e.getValue().asText());
                    }
                    detail += fields;
                }
                return detail;
            }
        } catch (IOException ignored) {
            // not JSON: fall through
        }
        return "The task board answered HTTP " + status + ".";
    }

    /** The task id in /api/tasks/{id}[/status], or null for the collection. */
    static Long idFrom(String path) {
        String[] parts = path.split("/");
        for (int i = 0; i + 1 < parts.length; i++) {
            if (parts[i].equals("tasks")) {
                try {
                    return Long.parseLong(parts[i + 1]);
                } catch (NumberFormatException e) {
                    return null;
                }
            }
        }
        return null;
    }
}
