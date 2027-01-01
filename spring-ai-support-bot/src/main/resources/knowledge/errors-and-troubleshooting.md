# Errors and troubleshooting

## Error format

Every API error is returned as application/problem+json (RFC 7807) with type, title,
status, detail and instance. Validation errors add an errors object that maps each field
to its message, for example {"title": "must not be blank"}.

## 400 Bad Request

A 400 means the request was rejected: a required field is missing, a value is too long,
the JSON is malformed or a status or priority is not one of the allowed values. Check the
errors object to see which field is wrong. The board form shows these messages under the
matching inputs.

## 404 Not Found

A 404 means the task does not exist, usually because someone else deleted it. The
response includes a taskId property. Reload the board to see the current tasks.

## 409 Conflict

A 409 means someone else changed the same task while you were editing it. Your change
was not saved. Reload the board, check the latest version of the task and make your
change again.

## The board does not load

If the board shows a network error banner, the API is not reachable. Check that the API
is running and that /actuator/health returns UP. When running locally with npm start, the board
expects the API on port 8080 and forwards /api to it.
