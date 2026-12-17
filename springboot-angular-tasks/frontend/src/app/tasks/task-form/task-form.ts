import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { ApiError } from '../api-error';
import {
  STATUS_LABELS,
  TASK_PRIORITIES,
  TASK_STATUSES,
  Task,
  TaskPriority,
  TaskRequest,
  TaskStatus,
} from '../task.model';
import { TaskStore } from '../task.store';

/** Limits enforced by the API's TaskRequest bean validation. */
export const TITLE_MAX = 120;
export const DESCRIPTION_MAX = 2000;

type Field = 'title' | 'description' | 'status' | 'priority' | 'dueDate';

/**
 * Create or edit form. Validates the same limits as the API, and when the API
 * still rejects the request, shows its per-field messages next to the inputs.
 */
@Component({
  selector: 'app-task-form',
  imports: [ReactiveFormsModule],
  templateUrl: './task-form.html',
  styleUrl: './task-form.css',
})
export class TaskForm {
  private readonly store = inject(TaskStore);

  /** Task to edit; omit to create a new one. */
  readonly task = input<Task | null>(null);
  readonly saved = output<Task>();
  readonly cancelled = output<void>();

  protected readonly statuses = TASK_STATUSES;
  protected readonly priorities = TASK_PRIORITIES;
  protected readonly labels = STATUS_LABELS;
  protected readonly titleMax = TITLE_MAX;
  protected readonly descriptionMax = DESCRIPTION_MAX;

  protected readonly saving = signal(false);
  /** Error not tied to a field (conflict, network, server). */
  protected readonly formError = signal<string | null>(null);

  protected readonly form = inject(FormBuilder).nonNullable.group({
    title: ['', [Validators.required, Validators.maxLength(TITLE_MAX), notBlank]],
    description: ['', Validators.maxLength(DESCRIPTION_MAX)],
    status: ['TODO' as TaskStatus],
    priority: ['MEDIUM' as TaskPriority],
    dueDate: [''],
  });

  constructor() {
    // Re-fill whenever the input changes: the board reuses this component when
    // the user clicks Edit on another card while the form is already open.
    effect(() => {
      const task = this.task();
      untracked(() => this.reset(task));
    });
  }

  private reset(task: Task | null): void {
    this.formError.set(null);
    this.form.reset(
      task
        ? {
            title: task.title,
            description: task.description ?? '',
            status: task.status,
            priority: task.priority,
            dueDate: task.dueDate ?? '',
          }
        : undefined,
    );
  }

  protected get isEdit(): boolean {
    return this.task() !== null;
  }

  /** Message to show under a field, client-side or from the API. */
  protected errorFor(field: Field): string | null {
    const control = this.form.controls[field];
    if (!control.errors || !(control.touched || control.dirty)) {
      return null;
    }
    const errors = control.errors;
    if (errors['server']) return errors['server'] as string;
    if (errors['required'] || errors['blank']) return 'Title is required';
    if (errors['maxlength']) return `Must be at most ${errors['maxlength'].requiredLength} characters`;
    return 'Invalid value';
  }

  async submit(): Promise<void> {
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    this.saving.set(true);
    this.formError.set(null);
    try {
      const existing = this.task();
      const saved = existing
        ? await this.store.update(existing.id, this.toRequest())
        : await this.store.create(this.toRequest());
      this.saved.emit(saved);
    } catch (e) {
      this.showApiError(e as ApiError);
    } finally {
      this.saving.set(false);
    }
  }

  private toRequest(): TaskRequest {
    const value = this.form.getRawValue();
    return {
      title: value.title.trim(),
      description: value.description.trim() || null,
      status: value.status,
      priority: value.priority,
      dueDate: value.dueDate || null,
    };
  }

  private showApiError(error: ApiError): void {
    let unmatched = false;
    for (const [field, message] of Object.entries(error.fieldErrors)) {
      const control = this.form.get(field);
      if (control) {
        control.setErrors({ server: message });
        control.markAsTouched();
      } else {
        unmatched = true;
      }
    }
    if (Object.keys(error.fieldErrors).length === 0 || unmatched) {
      this.formError.set(error.message);
    }
  }
}

function notBlank(control: { value: string }) {
  return control.value && control.value.trim().length === 0 ? { blank: true } : null;
}
