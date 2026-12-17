import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { aTask } from '../testing';
import { Board } from './board';

describe('Board', () => {
  let fixture: ComponentFixture<Board>;
  let http: HttpTestingController;
  let el: HTMLElement;

  beforeEach(async () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
    fixture = TestBed.createComponent(Board);
    el = fixture.nativeElement;
    fixture.detectChanges();
  });

  afterEach(() => {
    http.verify();
    vi.restoreAllMocks();
  });

  /** Lets the store's promise continuations run, then renders. */
  async function settle() {
    await new Promise((resolve) => setTimeout(resolve));
    await fixture.whenStable();
  }

  async function respond(body: object, status = 200) {
    http.expectOne('/api/tasks').flush(body, { status, statusText: status === 200 ? 'OK' : 'Error' });
    await settle();
  }

  const column = (status: string) => el.querySelector(`[aria-labelledby="col-${status}"]`)!;
  const titles = (status: string) => [...column(status).querySelectorAll('.title')].map((e) => e.textContent);

  it('shows a loading message until tasks arrive', async () => {
    expect(el.textContent).toContain('Loading tasks');
    await respond([]);
    expect(el.textContent).not.toContain('Loading tasks');
  });

  it('renders tasks in their status columns with counts', async () => {
    await respond([
      aTask({ title: 'Write spec', status: 'TODO' }),
      aTask({ title: 'Build API', status: 'IN_PROGRESS', overdue: true, dueDate: '2026-12-01' }),
      aTask({ title: 'Scaffold', status: 'DONE' }),
      aTask({ title: 'Plan', status: 'DONE' }),
    ]);

    expect(titles('TODO')).toEqual(['Write spec']);
    expect(titles('IN_PROGRESS')).toEqual(['Build API']);
    expect(titles('DONE')).toEqual(['Scaffold', 'Plan']);
    expect(column('DONE').querySelector('.count')?.textContent).toBe('2');
    expect(el.querySelector('.summary')?.textContent).toContain('4 tasks');
    expect(el.querySelector('.overdue-count')?.textContent).toBe('1 overdue');
  });

  it('shows an empty state per column', async () => {
    await respond([]);
    expect(el.querySelectorAll('.empty').length).toBe(3);
  });

  it('moves a card forward with PATCH and re-renders it in the next column', async () => {
    const task = aTask({ id: 5, title: 'Move me', status: 'TODO' });
    await respond([task]);

    (column('TODO').querySelector('[aria-label="Move forward"]') as HTMLButtonElement).click();
    const req = http.expectOne({ method: 'PATCH', url: '/api/tasks/5/status' });
    expect(req.request.body).toEqual({ status: 'IN_PROGRESS' });
    req.flush({ ...task, status: 'IN_PROGRESS' });
    await settle();

    expect(titles('TODO')).toEqual([]);
    expect(titles('IN_PROGRESS')).toEqual(['Move me']);
  });

  it('deletes a task only after confirmation', async () => {
    await respond([aTask({ id: 9, title: 'Old' })]);
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
    const deleteButton = () =>
      [...el.querySelectorAll('button')].find((b) => b.textContent?.trim() === 'Delete') as HTMLButtonElement;

    deleteButton().click();
    http.expectNone('/api/tasks/9');

    deleteButton().click();
    http.expectOne({ method: 'DELETE', url: '/api/tasks/9' }).flush(null, { status: 204, statusText: 'No Content' });
    await settle();

    expect(confirmSpy).toHaveBeenCalledWith('Delete "Old"?');
    expect(titles('TODO')).toEqual([]);
  });

  it('shows an error banner with a reload action', async () => {
    await respond({ detail: 'boom' }, 500);
    expect(el.querySelector('[role="alert"]')?.textContent).toContain('The server had a problem');

    (el.querySelector('[role="alert"] button') as HTMLButtonElement).click();
    await fixture.whenStable();
    await respond([aTask({ title: 'Back' })]);

    expect(el.querySelector('[role="alert"]')).toBeNull();
    expect(titles('TODO')).toEqual(['Back']);
  });

  const buttonNamed = (name: string) =>
    [...el.querySelectorAll('button')].find((b) => b.textContent?.trim() === name) as HTMLButtonElement;

  function type(selector: string, value: string) {
    const input = el.querySelector(selector) as HTMLInputElement;
    input.value = value;
    input.dispatchEvent(new Event('input'));
  }

  it('opens the form for a new task and adds the created task to the board', async () => {
    await respond([]);
    buttonNamed('New task').click();
    await fixture.whenStable();
    expect(el.querySelector('app-task-form h2')?.textContent).toBe('New task');
    expect(buttonNamed('New task').disabled).toBe(true);

    type('input[formControlName="title"]', 'Fresh');
    buttonNamed('Create task').click();
    await settle();
    http.expectOne({ method: 'POST', url: '/api/tasks' }).flush(aTask({ id: 50, title: 'Fresh' }));
    await settle();

    expect(el.querySelector('app-task-form')).toBeNull();
    expect(titles('TODO')).toEqual(['Fresh']);
  });

  it('edits a task from its card and closes the form on cancel', async () => {
    await respond([aTask({ id: 8, title: 'Edit me' })]);
    buttonNamed('Edit').click();
    await fixture.whenStable();

    expect(el.querySelector('app-task-form h2')?.textContent).toBe('Edit task');
    expect((el.querySelector('input[formControlName="title"]') as HTMLInputElement).value).toBe('Edit me');

    buttonNamed('Cancel').click();
    await fixture.whenStable();
    expect(el.querySelector('app-task-form')).toBeNull();
  });
});
