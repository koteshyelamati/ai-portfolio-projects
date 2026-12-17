import { HttpErrorResponse } from '@angular/common/http';

/** A user-facing view of a failed API call. */
export interface ApiError {
  status: number;
  /** One-line message suitable for a banner. */
  message: string;
  /** Field name -> validation message, from the RFC 7807 `errors` property on 400s. */
  fieldErrors: Record<string, string>;
}

interface ProblemDetail {
  title?: string;
  detail?: string;
  errors?: Record<string, unknown>;
}

/**
 * Converts an HTTP failure into an {@link ApiError}. Understands the API's
 * `application/problem+json` bodies and falls back to sensible messages for
 * network failures and non-JSON responses.
 */
export function toApiError(error: unknown): ApiError {
  if (!(error instanceof HttpErrorResponse)) {
    return { status: 0, message: 'Something went wrong. Please try again.', fieldErrors: {} };
  }
  if (error.status === 0) {
    return { status: 0, message: 'Cannot reach the server. Check your connection and try again.', fieldErrors: {} };
  }

  const problem = asProblem(error.error);
  const fieldErrors: Record<string, string> = {};
  for (const [field, message] of Object.entries(problem.errors ?? {})) {
    if (typeof message === 'string') {
      fieldErrors[field] = message;
    }
  }

  return { status: error.status, message: messageFor(error.status, problem), fieldErrors };
}

function asProblem(body: unknown): ProblemDetail {
  if (typeof body === 'string') {
    try {
      body = JSON.parse(body);
    } catch {
      return {};
    }
  }
  return body !== null && typeof body === 'object' ? (body as ProblemDetail) : {};
}

function messageFor(status: number, problem: ProblemDetail): string {
  if (status === 409) {
    return problem.detail ?? 'This task was changed by someone else. Reload and try again.';
  }
  if (status === 404) {
    return 'This task no longer exists.';
  }
  if (status >= 500) {
    return 'The server had a problem. Please try again.';
  }
  return problem.detail ?? problem.title ?? `Request failed (${status}).`;
}
