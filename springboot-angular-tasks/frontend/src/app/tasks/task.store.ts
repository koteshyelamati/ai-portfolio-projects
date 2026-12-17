import { Injectable, computed, inject, signal } from '@angular/core';
import { Observable, firstValueFrom } from 'rxjs';
import { ApiError, toApiError } from './api-error';
import { TASK_PRIORITIES, TASK_STATUSES, Task, TaskRequest, TaskStatus } from './task.model';
import { TaskService } from './task.service';

/**
 * Same order as the API's TaskService.DEFAULT_ORDER: earliest due date first
 * (undated last), then highest priority, then oldest (lowest id).
 */
export function boardOrder(a: Task, b: Task): number {
  if (a.dueDate !== b.dueDate) {
    if (a.dueDate === null) return 1;
    if (b.dueDate === null) return -1;
    return a.dueDate < b.dueDate ? -1 : 1;
  }
  const byPriority = TASK_PRIORITIES.indexOf(b.priority) - TASK_PRIORITIES.indexOf(a.priority);
  return byPriority !== 0 ? byPriority : a.id - b.id;
}

/** Signal-based state for the board: the task list plus loading and error state. */
@Injectable({ providedIn: 'root' })
export class TaskStore {
  private readonly api = inject(TaskService);

  private readonly _tasks = signal<Task[]>([]);
  private readonly _loading = signal(false);
  private readonly _error = signal<ApiError | null>(null);

  readonly tasks = this._tasks.asReadonly();
  readonly loading = this._loading.asReadonly();
  /** Last failure from load/move/delete; create and update report errors to the caller instead. */
  readonly error = this._error.asReadonly();

  /** Tasks grouped into board columns, each in board order. */
  readonly columns = computed(() => {
    const columns = Object.fromEntries(TASK_STATUSES.map((s) => [s, [] as Task[]])) as Record<TaskStatus, Task[]>;
    for (const task of [...this._tasks()].sort(boardOrder)) {
      columns[task.status].push(task);
    }
    return columns;
  });

  readonly overdueCount = computed(() => this._tasks().filter((t) => t.overdue).length);

  async load(): Promise<void> {
    this._loading.set(true);
    this._error.set(null);
    try {
      this._tasks.set(await firstValueFrom(this.api.list()));
    } catch (e) {
      this._error.set(toApiError(e));
    } finally {
      this._loading.set(false);
    }
  }

  /** Creates a task. Rejects with an {@link ApiError} so forms can show field errors. */
  async create(request: TaskRequest): Promise<Task> {
    const created = await this.call(() => this.api.create(request));
    this._tasks.update((tasks) => [...tasks, created]);
    return created;
  }

  /** Replaces a task's editable fields. Rejects with an {@link ApiError}. */
  async update(id: number, request: TaskRequest): Promise<Task> {
    const updated = await this.call(() => this.api.update(id, request));
    this.replace(updated);
    return updated;
  }

  /** Moves a task to another column. Failures land in {@link error}. */
  async move(task: Task, status: TaskStatus): Promise<void> {
    if (task.status === status) return;
    this._error.set(null);
    try {
      this.replace(await firstValueFrom(this.api.updateStatus(task.id, status)));
    } catch (e) {
      this.handleMutationError(task.id, toApiError(e));
    }
  }

  async remove(task: Task): Promise<void> {
    this._error.set(null);
    try {
      await firstValueFrom(this.api.delete(task.id));
      this._tasks.update((tasks) => tasks.filter((t) => t.id !== task.id));
    } catch (e) {
      this.handleMutationError(task.id, toApiError(e));
    }
  }

  clearError(): void {
    this._error.set(null);
  }

  private async call<T>(request: () => Observable<T>): Promise<T> {
    try {
      return await firstValueFrom(request());
    } catch (e) {
      throw toApiError(e);
    }
  }

  private replace(task: Task): void {
    this._tasks.update((tasks) => tasks.map((t) => (t.id === task.id ? task : t)));
  }

  /** A 404 means someone else deleted the task: drop it locally as well as reporting it. */
  private handleMutationError(id: number, error: ApiError): void {
    if (error.status === 404) {
      this._tasks.update((tasks) => tasks.filter((t) => t.id !== id));
    }
    this._error.set(error);
  }
}
