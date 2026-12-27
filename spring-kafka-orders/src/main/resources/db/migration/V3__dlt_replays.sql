-- Dead-letter records that have been re-published. The primary key is the record's position on
-- the DLT, so each record is replayed at most once; a concurrent second replay blocks on the
-- key and then fails.
create table dlt_replays (
    dlt_partition  integer      not null,
    dlt_offset     bigint       not null,
    event_id       uuid,
    target_topic   varchar(255) not null,
    replayed_at    timestamp with time zone not null,
    primary key (dlt_partition, dlt_offset)
);
