package com.kotesh.tasks.task;

public class TaskNotFoundException extends RuntimeException {

    private final long taskId;

    public TaskNotFoundException(long taskId) {
        super("Task " + taskId + " not found");
        this.taskId = taskId;
    }

    public long getTaskId() {
        return taskId;
    }
}
