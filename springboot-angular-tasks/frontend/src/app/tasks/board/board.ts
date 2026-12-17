import { Component, OnInit, inject, signal } from '@angular/core';
import { STATUS_LABELS, TASK_STATUSES, Task } from '../task.model';
import { TaskStore } from '../task.store';
import { TaskCard } from '../task-card/task-card';
import { TaskForm } from '../task-form/task-form';

/** The task board: one column per status, loaded from the API on start. */
@Component({
  selector: 'app-board',
  imports: [TaskCard, TaskForm],
  templateUrl: './board.html',
  styleUrl: './board.css',
})
export class Board implements OnInit {
  protected readonly store = inject(TaskStore);
  protected readonly statuses = TASK_STATUSES;
  protected readonly labels = STATUS_LABELS;

  /** The form being shown: a task to edit, 'new' to create, or null when closed. */
  protected readonly editing = signal<Task | 'new' | null>(null);

  ngOnInit(): void {
    void this.store.load();
  }

  protected openNew(): void {
    this.editing.set('new');
  }

  protected openEdit(task: Task): void {
    this.editing.set(task);
  }

  protected closeForm(): void {
    this.editing.set(null);
  }

  protected confirmRemove(task: Task): void {
    if (confirm(`Delete "${task.title}"?`)) {
      void this.store.remove(task);
    }
  }
}
