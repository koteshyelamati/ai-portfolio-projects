import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Task, TaskStatus } from '../task.model';
import { aTask } from '../testing';
import { TaskCard } from './task-card';

describe('TaskCard', () => {
  let fixture: ComponentFixture<TaskCard>;
  let el: HTMLElement;

  async function render(task: Task) {
    fixture = TestBed.createComponent(TaskCard);
    fixture.componentRef.setInput('task', task);
    await fixture.whenStable();
    el = fixture.nativeElement;
  }

  const button = (label: string) =>
    [...el.querySelectorAll('button')].find(
      (b) => b.getAttribute('aria-label') === label || b.textContent?.trim() === label,
    );

  it('shows title, description, priority and due date', async () => {
    await render(aTask({ title: 'Ship API', description: 'With tests', priority: 'HIGH', dueDate: '2026-12-20' }));
    expect(el.querySelector('.title')?.textContent).toBe('Ship API');
    expect(el.querySelector('.description')?.textContent).toBe('With tests');
    expect(el.querySelector('.priority-high')?.textContent).toBe('HIGH');
    expect(el.querySelector('.due')?.textContent).toContain('Dec 20, 2026');
    expect(el.querySelector('.overdue-badge')).toBeNull();
  });

  it('highlights overdue tasks', async () => {
    await render(aTask({ dueDate: '2026-12-01', overdue: true }));
    expect(el.classList).toContain('overdue');
    expect(el.querySelector('.overdue-badge')?.textContent).toBe('Overdue');
  });

  it('offers only the moves that exist for the column', async () => {
    await render(aTask({ status: 'TODO' }));
    expect(button('Move back')).toBeUndefined();
    expect(button('Move forward')).toBeDefined();

    await render(aTask({ status: 'DONE' }));
    expect(button('Move back')).toBeDefined();
    expect(button('Move forward')).toBeUndefined();
  });

  it('emits the neighbouring status and the edit/remove actions', async () => {
    await render(aTask({ status: 'IN_PROGRESS' }));
    const moves: TaskStatus[] = [];
    let edits = 0;
    let removes = 0;
    fixture.componentInstance.moved.subscribe((s) => moves.push(s));
    fixture.componentInstance.edit.subscribe(() => edits++);
    fixture.componentInstance.remove.subscribe(() => removes++);

    button('Move back')!.click();
    button('Move forward')!.click();
    button('Edit')!.click();
    button('Delete')!.click();

    expect(moves).toEqual(['TODO', 'DONE']);
    expect(edits).toBe(1);
    expect(removes).toBe(1);
  });
});
