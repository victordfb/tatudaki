create table integration_event (
    sequence bigint generated always as identity primary key,
    event_id uuid not null unique,
    topic text not null check (topic <> ''),
    event_key text not null check (event_key <> ''),
    type text not null check (type <> ''),
    payload bytea not null check (length(payload) > 0),
    created_at timestamptz not null,
    confirmed_at timestamptz
);

create index integration_event_pending_idx on integration_event (sequence) where confirmed_at is null;

create table processed_inbound_message (
    message_id uuid primary key,
    topic text not null check (topic <> ''),
    processed_at timestamptz not null
);
