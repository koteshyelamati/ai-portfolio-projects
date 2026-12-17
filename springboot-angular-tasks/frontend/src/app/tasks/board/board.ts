import { Component, OnInit, inject } from '@angular/core';
import { STATUS_LABELS, TASK_STATUSES, Task } from '../task.model';
import { TaskStore } from '../task.store';
import { TaskCard } from '../task-card/task-card';

/** The task board: one column per status, loaded from the API on start. */
@Component({
  selector: 'app-board',
  imports: [TaskCard],
  templateUrl: './board.html',
  styleUrl: './board.css',
})
export class Board implements OnInit {
  protected readonly store = inject(TaskStore);
  protected readonly statuses = TASK_STATUSES;
  protected readonly labels = STATUS_LABELS;

  ngOnInit(): void {
    void this.store.load();
  }

  protected confirmRemove(task: Task): void {
    if (confirm(`Delete "${task.title}"?`)) {
      void this.store.remove(task);
    }
  }
}
