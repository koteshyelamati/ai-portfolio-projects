package com.kotesh.orders.api;

import com.kotesh.orders.dlt.DeadLetterAlreadyReplayedException;
import com.kotesh.orders.dlt.DeadLetterNotFoundException;
import com.kotesh.orders.domain.IdempotencyKeyReusedException;
import com.kotesh.orders.domain.IllegalOrderTransitionException;
import com.kotesh.orders.domain.OrderNotFoundException;
import jakarta.validation.ConstraintViolationException;
import java.net.URI;
import java.util.LinkedHashMap;
import java.util.Map;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.ProblemDetail;
import org.springframework.http.ResponseEntity;
import org.springframework.lang.NonNull;
import org.springframework.orm.ObjectOptimisticLockingFailureException;
import org.springframework.validation.FieldError;
import org.springframework.validation.method.ParameterErrors;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.context.request.WebRequest;
import org.springframework.web.method.annotation.HandlerMethodValidationException;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;
import org.springframework.web.servlet.mvc.method.annotation.ResponseEntityExceptionHandler;

/** RFC 7807 problem details for every error the API returns. */
@RestControllerAdvice
public class ApiExceptionHandler extends ResponseEntityExceptionHandler {

    private static ProblemDetail problem(HttpStatus status, String type, String detail) {
        ProblemDetail problem = ProblemDetail.forStatusAndDetail(status, detail);
        problem.setType(URI.create("https://github.com/koteshyelamati/ai-portfolio-projects/tree/main/spring-kafka-orders#" + type));
        return problem;
    }

    @Override
    protected ResponseEntity<Object> handleMethodArgumentNotValid(@NonNull MethodArgumentNotValidException ex,
            @NonNull HttpHeaders headers, @NonNull HttpStatusCode status, @NonNull WebRequest request) {
        Map<String, String> errors = new LinkedHashMap<>();
        for (FieldError error : ex.getBindingResult().getFieldErrors()) {
            errors.putIfAbsent(error.getField(), error.getDefaultMessage());
        }
        ProblemDetail problem = problem(HttpStatus.BAD_REQUEST, "validation", "Request body has invalid fields");
        problem.setProperty("errors", errors);
        return ResponseEntity.badRequest().body(problem);
    }

    @Override
    protected ResponseEntity<Object> handleHandlerMethodValidationException(@NonNull HandlerMethodValidationException ex,
            @NonNull HttpHeaders headers, @NonNull HttpStatusCode status, @NonNull WebRequest request) {
        Map<String, String> errors = new LinkedHashMap<>();
        // With a constrained header parameter, Spring validates the whole method, so body
        // errors arrive here too: report those per field, like MethodArgumentNotValidException.
        ex.getParameterValidationResults().forEach(result -> {
            if (result instanceof ParameterErrors bean) {
                bean.getFieldErrors().forEach(e -> errors.putIfAbsent(e.getField(), e.getDefaultMessage()));
                return;
            }
            String name = result.getMethodParameter().getParameterName();
            RequestHeader header = result.getMethodParameter().getParameterAnnotation(RequestHeader.class);
            if (header != null && !header.name().isEmpty()) {
                name = header.name();
            }
            String key = name;
            result.getResolvableErrors().forEach(e -> errors.putIfAbsent(key, e.getDefaultMessage()));
        });
        ProblemDetail problem = problem(HttpStatus.BAD_REQUEST, "validation", "Request has invalid parameters");
        problem.setProperty("errors", errors);
        return ResponseEntity.badRequest().body(problem);
    }

    @ExceptionHandler(ConstraintViolationException.class)
    ProblemDetail constraintViolation(ConstraintViolationException ex) {
        return problem(HttpStatus.BAD_REQUEST, "validation", ex.getMessage());
    }

    @ExceptionHandler(MethodArgumentTypeMismatchException.class)
    ProblemDetail typeMismatch(MethodArgumentTypeMismatchException ex) {
        return problem(HttpStatus.BAD_REQUEST, "validation", "Invalid value for '" + ex.getName() + "'");
    }

    /** Domain rules the request validation doesn't cover (e.g. 3 decimal places in a price). */
    @ExceptionHandler(IllegalArgumentException.class)
    ProblemDetail invalidOrder(IllegalArgumentException ex) {
        return problem(HttpStatus.BAD_REQUEST, "validation", ex.getMessage());
    }

    @ExceptionHandler(OrderNotFoundException.class)
    ProblemDetail notFound(OrderNotFoundException ex) {
        return problem(HttpStatus.NOT_FOUND, "not-found", ex.getMessage());
    }

    @ExceptionHandler(DeadLetterNotFoundException.class)
    ProblemDetail deadLetterNotFound(DeadLetterNotFoundException ex) {
        return problem(HttpStatus.NOT_FOUND, "not-found", ex.getMessage());
    }

    @ExceptionHandler(DeadLetterAlreadyReplayedException.class)
    ProblemDetail alreadyReplayed(DeadLetterAlreadyReplayedException ex) {
        ProblemDetail problem = problem(HttpStatus.CONFLICT, "already-replayed", ex.getMessage());
        if (ex.getReplayedAt() != null) {
            problem.setProperty("replayedAt", ex.getReplayedAt().toString());
        }
        return problem;
    }

    @ExceptionHandler(IllegalOrderTransitionException.class)
    ProblemDetail illegalTransition(IllegalOrderTransitionException ex) {
        ProblemDetail problem = problem(HttpStatus.CONFLICT, "illegal-transition", ex.getMessage());
        problem.setProperty("currentStatus", ex.getFrom().name());
        return problem;
    }

    @ExceptionHandler(ObjectOptimisticLockingFailureException.class)
    ProblemDetail concurrentUpdate(ObjectOptimisticLockingFailureException ex) {
        return problem(HttpStatus.CONFLICT, "concurrent-update", "The order was changed by another request; retry");
    }

    @ExceptionHandler(IdempotencyKeyReusedException.class)
    ProblemDetail keyReused(IdempotencyKeyReusedException ex) {
        return problem(HttpStatus.UNPROCESSABLE_ENTITY, "idempotency-key-reused", ex.getMessage());
    }
}
