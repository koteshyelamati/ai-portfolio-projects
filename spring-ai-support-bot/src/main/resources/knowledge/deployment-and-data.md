# Deployment, data and backups

## Where the data is stored

Tasks are stored in a PostgreSQL 16 database. In the AWS deployment it runs on Amazon RDS,
and its password is managed by AWS Secrets Manager. When you run the API locally without
settings it uses an in-memory H2 database, and the tasks are lost when it stops.

## Backups and restores

On AWS, RDS takes automated daily backups that are kept for seven days, and the database
can be restored to any point in that window. A restore creates a new database instance.
Deleted tasks can only come back by restoring a backup, which also undoes every other
change made since then.

## Running with Docker

Run docker compose up --build in the project folder to start PostgreSQL, the API and the
board behind nginx on http://localhost:8081. docker compose down -v stops everything and
removes the database volume.

## Cross-origin requests

When the board is served from a different origin than the API, set CORS_ALLOWED_ORIGINS
on the API to a comma-separated list of allowed origins. The default allows
http://localhost:4200 for local development.
