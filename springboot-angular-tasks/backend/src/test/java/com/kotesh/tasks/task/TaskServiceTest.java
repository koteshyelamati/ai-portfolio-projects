package com.kotesh.tasks.task;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.time.Clock;
import java.time.LocalDate;
import java.time.ZoneOffset;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.orm.jpa.DataJpaTest;

@DataJpaTest
class TaskServiceTest {

    private static final LocalDate TODAY = LocalDate.of(2026, 12, 16);

    @Autowired
    private TaskRepository repository;

    private TaskService service;

    @BeforeEach
    void setUp() {
        var clock = Clock.fixed(TODAY.atStartOfDay().toInstant(ZoneOffset.UTC), ZoneOffset.UTC);
        service = new TaskService(repository, clock);
    }

    private TaskResponse create(String title, TaskStatus status, TaskPriority priority, LocalDate due) {
        return service.create(new TaskRequest(title, null, status, priority, due));
    }

    @Test
    void createAppliesDefaultsAndTrimsTitle() {
        var created = service.create(new TaskRequest("  Plan sprint  ", "notes", null, null, null));
        assertThat(created.title()).isEqualTo("Plan sprint");
        assertThat(created.status()).isEqualTo(TaskStatus.TODO);
        assertThat(created.priority()).isEqualTo(TaskPriority.MEDIUM);
        assertThat(created.overdue()).isFalse();
    }

    @Test
    void overdueFlagIgnoresDoneTasks() {
        var late = create("late", TaskStatus.TODO, null, TODAY.minusDays(1));
        var done = create("done", TaskStatus.DONE, null, TODAY.minusDays(1));
        assertThat(late.overdue()).isTrue();
        assertThat(done.overdue()).isFalse();
    }

    @Test
    void listSortsByDueDateThenPriority() {
        create("no date", null, TaskPriority.HIGH, null);
        create("later", null, TaskPriority.HIGH, TODAY.plusDays(5));
        create("soon low", null, TaskPriority.LOW, TODAY.plusDays(1));
        create("soon high", null, TaskPriority.HIGH, TODAY.plusDays(1));

        assertThat(service.list(null, false))
                .extracting(TaskResponse::title)
                .containsExactly("soon high", "soon low", "later", "no date");
    }

    @Test
    void listFiltersByStatusAndOverdue() {
        create("late todo", TaskStatus.TODO, null, TODAY.minusDays(2));
        create("late doing", TaskStatus.IN_PROGRESS, null, TODAY.minusDays(1));
        create("future todo", TaskStatus.TODO, null, TODAY.plusDays(1));

        assertThat(service.list(TaskStatus.TODO, false)).hasSize(2);
        assertThat(service.list(null, true))
                .extracting(TaskResponse::title)
                .containsExactly("late todo", "late doing");
        assertThat(service.list(TaskStatus.IN_PROGRESS, true))
                .extracting(TaskResponse::title)
                .containsExactly("late doing");
    }

    @Test
    void updateReplacesFieldsAndStatusUpdateMovesTask() {
        var id = create("draft", null, null, null).id();

        var updated = service.update(id, new TaskRequest("final", "desc", TaskStatus.IN_PROGRESS, TaskPriority.HIGH, TODAY));
        assertThat(updated)
                .extracting(TaskResponse::title, TaskResponse::status, TaskResponse::priority, TaskResponse::dueDate)
                .containsExactly("final", TaskStatus.IN_PROGRESS, TaskPriority.HIGH, TODAY);

        assertThat(service.updateStatus(id, TaskStatus.DONE).status()).isEqualTo(TaskStatus.DONE);
    }

    @Test
    void missingTaskThrowsNotFound() {
        assertThatThrownBy(() -> service.get(404)).isInstanceOf(TaskNotFoundException.class)
                .hasMessage("Task 404 not found");
        assertThatThrownBy(() -> service.delete(404)).isInstanceOf(TaskNotFoundException.class);
    }

    @Test
    void deleteRemovesTask() {
        var id = create("temp", null, null, null).id();
        service.delete(id);
        assertThat(repository.existsById(id)).isFalse();
    }
}
