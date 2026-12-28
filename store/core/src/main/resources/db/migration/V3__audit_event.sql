create table audit_event (
    id bigint generated always as identity primary key,
    occurred_at timestamptz not null,
    actor text not null check (actor <> ''),
    action text not null check (action <> ''),
    subject_type text not null check (subject_type <> ''),
    subject_id text,
    outcome text not null check (outcome in ('SUCCESS', 'FAILURE', 'DENIED')),
    before_state jsonb,
    after_state jsonb,
    reason text
);

create index audit_event_occurred_at_idx on audit_event (occurred_at desc);
create index audit_event_action_idx on audit_event (action, occurred_at desc);

create function audit_event_reject_change() returns trigger language plpgsql as
$$ begin raise exception 'audit_event is append-only'; end $$;

create trigger audit_event_no_row_change before update or delete on audit_event
    for each row execute function audit_event_reject_change();

create trigger audit_event_no_truncate before truncate on audit_event
    for each statement execute function audit_event_reject_change();
