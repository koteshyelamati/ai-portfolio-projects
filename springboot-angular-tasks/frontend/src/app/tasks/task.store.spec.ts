import { HttpErrorResponse } from '@angular/common/http';
import { TestBed } from '@angular/core/testing';
import { of, throwError } from 'rxjs';
import { ApiError } from './api-error';
import { Task } from './task.model';
import { TaskService } from './task.service';
import { TaskStore, boardOrder } from './task.store';
import { aTask } from './testing';

function failure(status: number, error: unknown = null) {
  return throwError(() => new HttpErrorResponse({ status, error }));
}

describe('boardOrder', () => {
  it('sorts by due date (undated last), then priority, then id', () => {
    const tasks: Task[] = [
      aTask({ id: 1, dueDate: null, priority: 'HIGH' }),
      aTask({ id: 2, dueDate: '2026-12-20', priority: 'LOW' }),
      aTask({ id: 3, dueDate: '2026-12-18', priority: 'LOW' }),
      aTask({ id: 4, dueDate: '2026-12-20', priority: 'HIGH' }),
      aTask({ id: 5, dueDate: '2026-12-20', priority: 'HIGH' }),
    ];
    expect([...tasks].sort(boardOrder).map((t) => t.id)).toEqual([3, 4, 5, 2, 1]);
  });
});

describe('TaskStore', () => {
  let api: { [K in keyof TaskService]: ReturnType<typeof vi.fn> };
  let store: TaskStore;

  beforeEach(() => {
    api = {
      list: vi.fn(),
      get: vi.fn(),
      create: vi.fn(),
      update: vi.fn(),
      updateStatus: vi.fn(),
      delete: vi.fn(),
    };
    TestBed.configureTestingModule({ providers: [{ provide: TaskService, useValue: api }] });
    store = TestBed.inject(TaskStore);
  });

  async function loadWith(tasks: Task[]) {
    api.list.mockReturnValue(of(tasks));
    await store.load();
  }

  it('loads tasks into status columns', async () => {
    await loadWith([
      aTask({ id: 1, status: 'DONE' }),
      aTask({ id: 2, status: 'TODO', overdue: true, dueDate: '2026-12-01' }),
      aTask({ id: 3, status: 'TODO' }),
    ]);

    const columns = store.columns();
    expect(columns.TODO.map((t) => t.id)).toEqual([2, 3]);
    expect(columns.IN_PROGRESS).toEqual([]);
    expect(columns.DONE.map((t) => t.id)).toEqual([1]);
    expect(store.overdueCount()).toBe(1);
    expect(store.loading()).toBe(false);
  });

  it('records a load failure', async () => {
    api.list.mockReturnValue(failure(0, new ProgressEvent('error')));
    await store.load();
    expect(store.error()?.message).toContain('Cannot reach the server');
    expect(store.loading()).toBe(false);
  });

  it('adds created tasks and replaces updated ones', async () => {
    await loadWith([aTask({ id: 1, title: 'Old' })]);
    api.create.mockReturnValue(of(aTask({ id: 2, title: 'New' })));
    api.update.mockReturnValue(of(aTask({ id: 1, title: 'Renamed' })));

    await store.create({ title: 'New' });
    await store.update(1, { title: 'Renamed' });

    expect(store.tasks().map((t) => t.title)).toEqual(['Renamed', 'New']);
  });

  it('rejects create with field errors and leaves the list unchanged', async () => {
    await loadWith([]);
    api.create.mockReturnValue(failure(400, { detail: 'Request validation failed', errors: { title: 'must not be blank' } }));

    const error = (await store.create({ title: '' }).catch((e: ApiError) => e)) as ApiError;
    expect(error.fieldErrors).toEqual({ title: 'must not be blank' });
    expect(store.tasks()).toEqual([]);
    expect(store.error()).toBeNull();
  });

  it('moves a task between columns', async () => {
    const task = aTask({ id: 1, status: 'TODO' });
    await loadWith([task]);
    api.updateStatus.mockReturnValue(of({ ...task, status: 'IN_PROGRESS' }));

    await store.move(task, 'IN_PROGRESS');

    expect(api.updateStatus).toHaveBeenCalledWith(1, 'IN_PROGRESS');
    expect(store.columns().IN_PROGRESS.map((t) => t.id)).toEqual([1]);
  });

  it('skips the API when moving to the same column', async () => {
    const task = aTask({ status: 'DONE' });
    await loadWith([task]);
    await store.move(task, 'DONE');
    expect(api.updateStatus).not.toHaveBeenCalled();
  });

  it('removes tasks, and drops tasks that were deleted elsewhere (404)', async () => {
    const a = aTask({ id: 1 });
    const b = aTask({ id: 2 });
    await loadWith([a, b]);
    api.delete.mockReturnValue(of(undefined));
    api.updateStatus.mockReturnValue(failure(404, { detail: 'Task 2 not found' }));

    await store.remove(a);
    await store.move(b, 'DONE');

    expect(store.tasks()).toEqual([]);
    expect(store.error()?.message).toBe('This task no longer exists.');
  });

  it('keeps the task and reports a conflict on 409', async () => {
    const task = aTask({ id: 1 });
    await loadWith([task]);
    api.updateStatus.mockReturnValue(failure(409, { detail: 'The task was changed by someone else; reload and try again' }));

    await store.move(task, 'DONE');

    expect(store.tasks()).toEqual([task]);
    expect(store.error()?.status).toBe(409);
    store.clearError();
    expect(store.error()).toBeNull();
  });
});
