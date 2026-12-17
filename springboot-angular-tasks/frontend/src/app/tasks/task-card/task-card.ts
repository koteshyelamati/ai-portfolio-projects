import { Component, computed, input, output } from '@angular/core';
import { DatePipe } from '@angular/common';
import { TASK_STATUSES, Task, TaskStatus } from '../task.model';

/** One card on the board, with actions to move it between columns, edit or delete it. */
@Component({
  selector: 'app-task-card',
  imports: [DatePipe],
  templateUrl: './task-card.html',
  styleUrl: './task-card.css',
  host: { '[class.overdue]': 'task().overdue', role: 'listitem' },
})
export class TaskCard {
  readonly task = input.required<Task>();

  readonly moved = output<TaskStatus>();
  readonly edit = output<void>();
  readonly remove = output<void>();

  private readonly columnIndex = computed(() => TASK_STATUSES.indexOf(this.task().status));
  protected readonly previousStatus = computed(() => TASK_STATUSES[this.columnIndex() - 1] ?? null);
  protected readonly nextStatus = computed(() => TASK_STATUSES[this.columnIndex() + 1] ?? null);
}
