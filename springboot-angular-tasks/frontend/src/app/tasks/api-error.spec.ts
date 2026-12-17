import { HttpErrorResponse } from '@angular/common/http';
import { toApiError } from './api-error';

function httpError(status: number, error: unknown): HttpErrorResponse {
  return new HttpErrorResponse({ status, error, url: '/api/tasks' });
}

describe('toApiError', () => {
  it('maps RFC 7807 validation errors to field messages', () => {
    const result = toApiError(
      httpError(400, {
        title: 'Invalid request',
        status: 400,
        detail: 'Request validation failed',
        errors: { title: 'must not be blank', description: 'size must be between 0 and 2000' },
      }),
    );

    expect(result).toEqual({
      status: 400,
      message: 'Request validation failed',
      fieldErrors: { title: 'must not be blank', description: 'size must be between 0 and 2000' },
    });
  });

  it('parses problem bodies delivered as text', () => {
    const body = JSON.stringify({ detail: 'Request validation failed', errors: { title: 'too long' } });
    expect(toApiError(httpError(400, body)).fieldErrors).toEqual({ title: 'too long' });
  });

  it('ignores non-string field error values', () => {
    expect(toApiError(httpError(400, { errors: { title: 42 } })).fieldErrors).toEqual({});
  });

  it('uses the API detail for optimistic-lock conflicts', () => {
    const result = toApiError(httpError(409, { detail: 'The task was changed by someone else; reload and try again' }));
    expect(result.status).toBe(409);
    expect(result.message).toContain('changed by someone else');
  });

  it('explains 404s and 5xx without leaking server details', () => {
    expect(toApiError(httpError(404, { detail: 'Task 9 not found' })).message).toBe('This task no longer exists.');
    expect(toApiError(httpError(500, { detail: 'NullPointerException' })).message).toBe(
      'The server had a problem. Please try again.',
    );
  });

  it('reports network failures', () => {
    expect(toApiError(httpError(0, new ProgressEvent('error'))).message).toContain('Cannot reach the server');
  });

  it('handles non-HTTP errors and non-JSON bodies', () => {
    expect(toApiError(new Error('boom')).status).toBe(0);
    expect(toApiError(httpError(400, '<html>Bad</html>')).message).toBe('Request failed (400).');
  });
});
