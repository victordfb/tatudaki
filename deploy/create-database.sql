-- Idempotent provisioning of one role and its database.
-- Run through psql with :role_name and :role_password set by create-databases.ps1.
-- Never DROPs anything. Password text must not reach the server log.

SET log_statement = 'none';
SET log_min_duration_statement = -1;
SET log_min_error_statement = panic;

SELECT EXISTS (SELECT FROM pg_roles WHERE rolname = :'role_name') AS role_existed \gset
SELECT EXISTS (SELECT FROM pg_database WHERE datname = :'role_name') AS db_existed \gset

SELECT format('CREATE ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %L', :'role_name', :'role_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'role_name') \gexec

SELECT format('ALTER ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %L', :'role_name', :'role_password') \gexec

SELECT format('CREATE DATABASE %I OWNER %I', :'role_name', :'role_name')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = :'role_name') \gexec

SELECT format('ALTER DATABASE %I OWNER TO %I', :'role_name', :'role_name')
FROM pg_database
WHERE datname = :'role_name' AND pg_get_userbyid(datdba) <> :'role_name' \gexec

SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', :'role_name') \gexec

SELECT format(
    '%s: role %s, database %s, owner %s',
    :'role_name',
    CASE WHEN :'role_existed' = 't' THEN 'exists' ELSE 'created' END,
    CASE WHEN :'db_existed' = 't' THEN 'exists' ELSE 'created' END,
    (SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = :'role_name')
);
