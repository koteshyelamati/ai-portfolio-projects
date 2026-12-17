import { Task } from './task.model';

let nextId = 1;

/** Builds a Task with sensible defaults for tests. */
export function aTask(overrides: Partial<Task> = {}): Task {
  const id = overrides.id ?? nextId++;
  return {
    id,
    title: `Task ${id}`,
    description: null,
    status: 'TODO',
    priority: 'MEDIUM',
    dueDate: null,
    overdue: false,
    createdAt: '2026-12-17T10:00:00Z',
    updatedAt: '2026-12-17T10:00:00Z',
    ...overrides,
  };
}
