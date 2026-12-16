package com.kotesh.tasks.task;

import java.time.Clock;
import java.time.LocalDate;
import java.util.Comparator;
import java.util.List;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
@Transactional(readOnly = true)
public class TaskService {

    /**
     * Earliest due date first (undated last), then highest priority, then oldest.
     * Sorted in memory: priority is stored as a string, so SQL ordering would be
     * alphabetical, and Hibernate criteria queries don't support NULLS LAST.
     */
    static final Comparator<Task> DEFAULT_ORDER = Comparator
            .comparing(Task::getDueDate, Comparator.nullsLast(Comparator.naturalOrder()))
            .thenComparing(Task::getPriority, Comparator.reverseOrder())
            .thenComparing(Task::getId);

    private final TaskRepository repository;
    private final Clock clock;

    public TaskService(TaskRepository repository, Clock clock) {
        this.repository = repository;
        this.clock = clock;
    }

    public List<TaskResponse> list(TaskStatus status, boolean overdueOnly) {
        LocalDate today = today();
        List<Task> tasks;
        if (overdueOnly) {
            tasks = repository.findByDueDateBeforeAndStatusNot(today, TaskStatus.DONE);
            if (status != null) {
                tasks = tasks.stream().filter(t -> t.getStatus() == status).toList();
            }
        } else if (status != null) {
            tasks = repository.findByStatus(status);
        } else {
            tasks = repository.findAll();
        }
        return tasks.stream().sorted(DEFAULT_ORDER).map(t -> TaskResponse.from(t, today)).toList();
    }

    public TaskResponse get(long id) {
        return TaskResponse.from(find(id), today());
    }

    @Transactional
    public TaskResponse create(TaskRequest request) {
        var task = new Task(request.title().strip());
        apply(task, request);
        return TaskResponse.from(repository.saveAndFlush(task), today());
    }

    @Transactional
    public TaskResponse update(long id, TaskRequest request) {
        var task = find(id);
        task.setTitle(request.title().strip());
        apply(task, request);
        return TaskResponse.from(repository.saveAndFlush(task), today());
    }

    @Transactional
    public TaskResponse updateStatus(long id, TaskStatus status) {
        var task = find(id);
        task.setStatus(status);
        return TaskResponse.from(repository.saveAndFlush(task), today());
    }

    @Transactional
    public void delete(long id) {
        repository.delete(find(id));
    }

    private void apply(Task task, TaskRequest request) {
        task.setDescription(request.description());
        task.setStatus(request.status() != null ? request.status() : TaskStatus.TODO);
        task.setPriority(request.priority() != null ? request.priority() : TaskPriority.MEDIUM);
        task.setDueDate(request.dueDate());
    }

    private Task find(long id) {
        return repository.findById(id).orElseThrow(() -> new TaskNotFoundException(id));
    }

    private LocalDate today() {
        return LocalDate.now(clock);
    }
}
