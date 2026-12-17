import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Task } from '../task.model';
import { aTask } from '../testing';
import { TaskForm } from './task-form';

describe('TaskForm', () => {
  let fixture: ComponentFixture<TaskForm>;
  let http: HttpTestingController;
  let el: HTMLElement;
  let saved: Task[];

  async function render(task: Task | null = null) {
    TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
    http = TestBed.inject(HttpTestingController);
    fixture = TestBed.createComponent(TaskForm);
    fixture.componentRef.setInput('task', task);
    saved = [];
    fixture.componentInstance.saved.subscribe((t) => saved.push(t));
    el = fixture.nativeElement;
    await fixture.whenStable();
  }

  async function settle() {
    await new Promise((resolve) => setTimeout(resolve));
    await fixture.whenStable();
  }

  function type(selector: string, value: string) {
    const input = el.querySelector(selector) as HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;
    input.value = value;
    input.dispatchEvent(new Event(input instanceof HTMLSelectElement ? 'change' : 'input'));
  }

  async function submit() {
    (el.querySelector('button[type="submit"]') as HTMLButtonElement).click();
    await settle();
  }

  const fieldError = (field: string) => el.querySelector(`[data-field="${field}"]`)?.textContent?.trim();

  afterEach(() => http.verify());

  it('blocks submit and shows client-side errors for a blank or too-long title', async () => {
    await render();
    type('input[formControlName="title"]', '   ');
    await submit();
    expect(fieldError('title')).toBe('Title is required');

    type('input[formControlName="title"]', 'x'.repeat(121));
    await fixture.whenStable();
    expect(fieldError('title')).toBe('Must be at most 120 characters');
    http.expectNone('/api/tasks');
  });

  it('creates a task with trimmed values and nulls for empty optional fields', async () => {
    await render();
    type('input[formControlName="title"]', '  Write docs  ');
    type('select[formControlName="priority"]', 'HIGH');
    await submit();

    const req = http.expectOne({ method: 'POST', url: '/api/tasks' });
    expect(req.request.body).toEqual({
      title: 'Write docs',
      description: null,
      status: 'TODO',
      priority: 'HIGH',
      dueDate: null,
    });
    const created = aTask({ id: 1, title: 'Write docs', priority: 'HIGH' });
    req.flush(created);
    await settle();

    expect(saved).toEqual([created]);
  });

  it('pre-fills the form when editing and sends a full PUT', async () => {
    const task = aTask({ id: 4, title: 'Old', description: 'Notes', status: 'IN_PROGRESS', dueDate: '2026-12-24' });
    await render(task);
    expect((el.querySelector('input[formControlName="title"]') as HTMLInputElement).value).toBe('Old');
    expect(el.querySelector('h2')?.textContent).toBe('Edit task');

    type('input[formControlName="title"]', 'New');
    await submit();

    const req = http.expectOne({ method: 'PUT', url: '/api/tasks/4' });
    expect(req.request.body).toEqual({
      title: 'New',
      description: 'Notes',
      status: 'IN_PROGRESS',
      priority: 'MEDIUM',
      dueDate: '2026-12-24',
    });
    req.flush({ ...task, title: 'New' });
    await settle();
    expect(saved[0].title).toBe('New');
  });

  it('shows the API field errors from a 400 next to the inputs', async () => {
    await render();
    type('input[formControlName="title"]', 'Valid locally');
    await submit();

    http.expectOne('/api/tasks').flush(
      { title: 'Invalid request', detail: 'Request validation failed', errors: { title: 'must not be blank', dueDate: 'bad date' } },
      { status: 400, statusText: 'Bad Request' },
    );
    await settle();

    expect(fieldError('title')).toBe('must not be blank');
    expect(fieldError('dueDate')).toBe('bad date');
    expect(el.querySelector('.form-error')).toBeNull();
    expect(saved).toEqual([]);
  });

  it('shows a banner for conflicts and keeps the form open', async () => {
    await render(aTask({ id: 2 }));
    await submit();

    http
      .expectOne('/api/tasks/2')
      .flush({ detail: 'The task was changed by someone else; reload and try again' }, { status: 409, statusText: 'Conflict' });
    await settle();

    expect(el.querySelector('.form-error')?.textContent).toContain('changed by someone else');
    expect((el.querySelector('button[type="submit"]') as HTMLButtonElement).disabled).toBe(false);
  });

  it('re-fills the form and clears errors when switched to another task', async () => {
    await render(aTask({ id: 1, title: 'First' }));
    type('input[formControlName="title"]', '');
    await fixture.whenStable();
    expect(fieldError('title')).toBe('Title is required');

    fixture.componentRef.setInput('task', aTask({ id: 2, title: 'Second', priority: 'LOW' }));
    await fixture.whenStable();

    expect((el.querySelector('input[formControlName="title"]') as HTMLInputElement).value).toBe('Second');
    expect((el.querySelector('select[formControlName="priority"]') as HTMLSelectElement).value).toBe('LOW');
    expect(fieldError('title')).toBeUndefined();
  });

  it('emits cancelled', async () => {
    await render();
    let cancelled = 0;
    fixture.componentInstance.cancelled.subscribe(() => cancelled++);
    (el.querySelector('button.secondary') as HTMLButtonElement).click();
    expect(cancelled).toBe(1);
  });
});
