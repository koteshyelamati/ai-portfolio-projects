package com.kotesh.supportbot.web;

import com.kotesh.supportbot.board.BoardAgent;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotNull;
import java.util.Optional;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ProblemDetail;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * {@code POST /api/actions/{id}/confirm}: the user's yes or no to a delete the bot asked about.
 * An id can be answered once; unknown, used and expired ids are 404.
 */
@RestController
@RequestMapping("/api/actions")
class ActionController {

    record ConfirmRequest(@NotNull Boolean approved) {
    }

    private final ObjectProvider<BoardAgent> agent;

    ActionController(ObjectProvider<BoardAgent> agent) {
        this.agent = agent;
    }

    @PostMapping("/{id}/confirm")
    ResponseEntity<?> confirm(@PathVariable String id, @Valid @RequestBody ConfirmRequest request) {
        BoardAgent board = agent.getIfAvailable();
        var confirmation = board == null ? Optional.<BoardAgent.Confirmation>empty()
                : board.confirm(id, request.approved());
        if (confirmation.isEmpty()) {
            ProblemDetail problem = ProblemDetail.forStatusAndDetail(HttpStatus.NOT_FOUND,
                    "No delete is waiting for confirmation under this id. It may have been answered already or expired.");
            problem.setTitle("Action not found");
            problem.setProperty("actionId", id);
            return ResponseEntity.status(HttpStatus.NOT_FOUND).contentType(MediaType.APPLICATION_PROBLEM_JSON).body(problem);
        }
        return ResponseEntity.ok(confirmation.get());
    }
}
