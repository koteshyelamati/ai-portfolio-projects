# Priorities, due dates and overdue tasks

## Priorities

A task's priority is Low, Medium or High. New tasks get Medium unless you choose another
priority. Priority only changes the order of cards. The board does not send reminders
or notifications before a due date or deadline.

## Due dates

A due date is optional and is a calendar date without a time, for example 2027-01-15.
You can remove a due date by clearing the field in the edit form and saving.

## When is a task overdue

A task counts as overdue when its due date is before today and its status is not DONE. A task
due today is not overdue yet. Moving an overdue task to Done clears the Overdue mark.
The date used for today is the API server's local date, not the date on your computer.

## Show only overdue tasks

The board header shows how many tasks are overdue, for example "3 overdue". Through the API, list only
overdue tasks with GET /api/tasks?overdue=true, and combine it with a status filter such
as ?overdue=true&status=IN_PROGRESS.

## How cards are ordered

In every column, cards are ordered by due date with the earliest first, and tasks
without a due date come last. Cards with the same due date are ordered by priority,
High first, and then by age, oldest first. You cannot reorder cards by dragging them.
