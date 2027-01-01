# Using the REST API

## Endpoints

The board is backed by a REST API under /api/tasks. GET /api/tasks lists tasks,
GET /api/tasks/{id} returns one task, POST /api/tasks creates a task and returns 201 with
a Location header, PUT /api/tasks/{id} replaces a task, PATCH /api/tasks/{id}/status
changes only the status and DELETE /api/tasks/{id} deletes it and returns 204.

## Request and response fields

A create or update request has title, description, status, priority and dueDate. Status
defaults to TODO and priority to MEDIUM. Responses add id, overdue, createdAt and
updatedAt. Dates use the ISO format, such as 2027-01-15.

## Filtering the list

GET /api/tasks accepts status=TODO, status=IN_PROGRESS or status=DONE, and overdue=true.
There is no paging: the list returns every matching task in board order.

## Authentication

The API has no sign-in or API keys of its own. In the AWS deployment it is only reachable
through the CloudFront distribution, and access control is left to the network in front
of it.

## Health checks

GET /actuator/health returns the service status for load balancers, and
/actuator/health/liveness and /actuator/health/readiness are the separate probes.
