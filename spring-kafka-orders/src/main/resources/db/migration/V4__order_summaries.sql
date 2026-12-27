-- Read model kept by the projection consumer from the event snapshots. order_version is the
-- version of the snapshot last applied; older or equal snapshots are dropped.
create table order_summaries (
    order_id       uuid          primary key,
    customer_id    varchar(64)   not null,
    status         varchar(16)   not null,
    currency       varchar(3)    not null,
    total          numeric(12,2) not null,
    line_count     integer       not null,
    order_version  bigint        not null,
    last_event_id  uuid          not null,
    occurred_at    timestamp with time zone not null,
    projected_at   timestamp with time zone not null
);

create index order_summaries_customer_idx on order_summaries (customer_id, occurred_at);
