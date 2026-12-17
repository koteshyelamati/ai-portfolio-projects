import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { API_BASE_URL, TaskService } from './task.service';
import { aTask } from './testing';

describe('TaskService', () => {
  let service: TaskService;
  let http: HttpTestingController;

  function setup(baseUrl?: string) {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        ...(baseUrl ? [{ provide: API_BASE_URL, useValue: baseUrl }] : []),
      ],
    });
    service = TestBed.inject(TaskService);
    http = TestBed.inject(HttpTestingController);
  }

  afterEach(() => http.verify());

  it('lists tasks without query params by default', () => {
    setup();
    const tasks = [aTask(), aTask()];
    let result: unknown;
    service.list().subscribe((t) => (result = t));

    const req = http.expectOne('/api/tasks');
    expect(req.request.method).toBe('GET');
    expect(req.request.params.keys()).toEqual([]);
    req.flush(tasks);
    expect(result).toEqual(tasks);
  });

  it('passes status and overdue filters as query params', () => {
    setup();
    service.list({ status: 'IN_PROGRESS', overdue: true }).subscribe();

    const req = http.expectOne((r) => r.url === '/api/tasks');
    expect(req.request.params.get('status')).toBe('IN_PROGRESS');
    expect(req.request.params.get('overdue')).toBe('true');
    req.flush([]);
  });

  it('creates a task with POST', () => {
    setup();
    const body = { title: 'Write tests', priority: 'HIGH' as const };
    service.create(body).subscribe();

    const req = http.expectOne('/api/tasks');
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual(body);
    req.flush(aTask({ title: 'Write tests', priority: 'HIGH' }), { status: 201, statusText: 'Created' });
  });

  it('gets, updates and deletes by id', () => {
    setup();
    service.get(7).subscribe();
    http.expectOne({ method: 'GET', url: '/api/tasks/7' }).flush(aTask({ id: 7 }));

    service.update(7, { title: 'Renamed' }).subscribe();
    const put = http.expectOne({ method: 'PUT', url: '/api/tasks/7' });
    expect(put.request.body).toEqual({ title: 'Renamed' });
    put.flush(aTask({ id: 7, title: 'Renamed' }));

    service.delete(7).subscribe();
    http.expectOne({ method: 'DELETE', url: '/api/tasks/7' }).flush(null, { status: 204, statusText: 'No Content' });
  });

  it('moves a task with PATCH /status', () => {
    setup();
    service.updateStatus(3, 'DONE').subscribe();

    const req = http.expectOne({ method: 'PATCH', url: '/api/tasks/3/status' });
    expect(req.request.body).toEqual({ status: 'DONE' });
    req.flush(aTask({ id: 3, status: 'DONE' }));
  });

  it('uses a configured API base URL and trims trailing slashes', () => {
    setup('https://api.example.com/api/');
    service.list().subscribe();
    http.expectOne('https://api.example.com/api/tasks').flush([]);
  });
});
