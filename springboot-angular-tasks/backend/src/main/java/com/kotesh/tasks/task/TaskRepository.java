package com.kotesh.tasks.task;

import java.time.LocalDate;
import java.util.List;
import org.springframework.data.domain.Sort;
import org.springframework.data.jpa.repository.JpaRepository;

public interface TaskRepository extends JpaRepository<Task, Long> {

    List<Task> findByStatus(TaskStatus status, Sort sort);

    List<Task> findByDueDateBeforeAndStatusNot(LocalDate date, TaskStatus status, Sort sort);
}
