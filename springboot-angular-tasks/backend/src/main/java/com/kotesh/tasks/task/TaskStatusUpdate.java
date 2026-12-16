package com.kotesh.tasks.task;

import jakarta.validation.constraints.NotNull;

/** Body for moving a task between board columns. */
public record TaskStatusUpdate(@NotNull TaskStatus status) {}
