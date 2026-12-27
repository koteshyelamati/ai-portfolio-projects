-- Housekeeping deletes processed-event rows by age; without this it scans the whole table.
-- (outbox deletes use outbox_unsent_idx on (sent_at, id).)
create index processed_events_processed_at_idx on processed_events (processed_at);
