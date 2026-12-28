create table baseline_marker (
    id smallint primary key,
    created_at timestamptz not null default now()
);

insert into baseline_marker (id) values (1);
