package com.kotesh.tasks.task;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.LocalDate;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.orm.jpa.DataJpaTest;
import org.springframework.boot.test.autoconfigure.orm.jpa.TestEntityManager;
import org.springframework.data.domain.Sort;

@DataJpaTest
class TaskRepositoryTest {

    @Autowired
    private TaskRepository repository;

    @Autowired
    private TestEntityManager em;

    private Task task(String title, TaskStatus status, LocalDate due) {
        var t = new Task(title);
        t.setStatus(status);
        t.setDueDate(due);
        return em.persist(t);
    }

    @Test
    void persistSetsDefaultsAndTimestamps() {
        var saved = repository.saveAndFlush(new Task("Write README"));
        assertThat(saved.getId()).isNotNull();
        assertThat(saved.getStatus()).isEqualTo(TaskStatus.TODO);
        assertThat(saved.getPriority()).isEqualTo(TaskPriority.MEDIUM);
        assertThat(saved.getCreatedAt()).isNotNull().isEqualTo(saved.getUpdatedAt());
    }

    @Test
    void findByStatusFiltersAndSorts() {
        task("b", TaskStatus.DONE, null);
        task("c", TaskStatus.TODO, null);
        task("a", TaskStatus.TODO, null);

        var todo = repository.findByStatus(TaskStatus.TODO, Sort.by("title"));

        assertThat(todo).extracting(Task::getTitle).containsExactly("a", "c");
    }

    @Test
    void findOverdueExcludesDoneAndFutureTasks() {
        var today = LocalDate.of(2026, 12, 16);
        task("late", TaskStatus.IN_PROGRESS, today.minusDays(1));
        task("late but done", TaskStatus.DONE, today.minusDays(3));
        task("due today", TaskStatus.TODO, today);
        task("no date", TaskStatus.TODO, null);

        var overdue = repository.findByDueDateBeforeAndStatusNot(today, TaskStatus.DONE, Sort.by("dueDate"));

        assertThat(overdue).extracting(Task::getTitle).containsExactly("late");
    }
}
