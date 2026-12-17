/** Mirrors the Spring Boot API DTOs (TaskResponse / TaskRequest). */

export type TaskStatus = 'TODO' | 'IN_PROGRESS' | 'DONE';
export type TaskPriority = 'LOW' | 'MEDIUM' | 'HIGH';

/** Board columns, left to right. */
export const TASK_STATUSES: readonly TaskStatus[] = ['TODO', 'IN_PROGRESS', 'DONE'];
export const TASK_PRIORITIES: readonly TaskPriority[] = ['LOW', 'MEDIUM', 'HIGH'];

export const STATUS_LABELS: Record<TaskStatus, string> = {
  TODO: 'To do',
  IN_PROGRESS: 'In progress',
  DONE: 'Done',
};

export interface Task {
  id: number;
  title: string;
  description: string | null;
  status: TaskStatus;
  priority: TaskPriority;
  /** ISO date (yyyy-MM-dd) or null. */
  dueDate: string | null;
  /** True when the due date has passed and the task is not DONE (computed by the API). */
  overdue: boolean;
  createdAt: string;
  updatedAt: string;
}

/** Body for create (POST) and full update (PUT). Omitted status/priority use API defaults. */
export interface TaskRequest {
  title: string;
  description?: string | null;
  status?: TaskStatus;
  priority?: TaskPriority;
  dueDate?: string | null;
}

export interface TaskFilter {
  status?: TaskStatus;
  overdue?: boolean;
}
