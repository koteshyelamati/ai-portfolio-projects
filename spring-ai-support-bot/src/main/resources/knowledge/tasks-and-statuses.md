# Tasks and statuses

## The three statuses

Every task has one of three statuses: TODO (shown as To do), IN_PROGRESS (shown as
In progress) and DONE. The status decides which column the card is in.

## Move a task to another column

Use the arrow buttons on a card to move it to the neighbouring column: from To do to
In progress, from In progress to Done, or back again. A card can only move one column
at a time on the board. Through the API you can set any status directly with
PATCH /api/tasks/{id}/status and a body such as {"status": "DONE"}.

## Edit a task

Choose Edit on a card to change its title, description, status, priority or due date.
Saving replaces every editable field, so a field you clear in the form is cleared on
the task as well.

## Delete a task

Choose Delete on a card and confirm. Deleting is permanent: there is no trash or undo,
and the task cannot be restored afterwards. If you only want it off the board, move it
to Done instead.

## Title and description limits

The title is required and can be at most 120 characters long. Leading and trailing
spaces are removed. The description is optional, and its maximum length is 2000
characters. The form shows
a message under the field when a value is too long.
