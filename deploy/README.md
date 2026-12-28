# deploy

Compose project `tatudaki` plus provisioning and release scripts; created in #39 [M4-1] and #105 [ML-1].

## Database provisioning (`create-databases.ps1`)

Creates, on the shared LocalPlatform PostgreSQL, one role and one database each (same name, role owns the database, closed to everyone else): `tatudaki_store`, `tatudaki_store_dev`, `tatudaki_relay`, `tatudaki_relay_dev`. Schemas belong to Flyway (#69), not to this script.

Prerequisites: LocalPlatform PostgreSQL running as container `localplatform-postgres`, `docker` on PATH, PowerShell 5.1 or 7. No PostgreSQL client is needed on the host.

Usage:

```powershell
Copy-Item deploy/.env.example deploy/.env   # then put real passwords in deploy/.env (git ignores it)
./deploy/create-databases.ps1               # idempotent; prints created/exists per database
./deploy/create-databases.ps1 -Verify       # creates nothing; checks 4 own connections work and 12 cross connections are denied
```

Parameters (all optional): `-EnvFile`, `-Container` (default `localplatform-postgres`), `-SuperUser` (default `postgres`).

Passwords: at least 16 characters from `A-Za-z0-9_.~+=-` (for example `openssl rand -hex 24`), one per database. They are re-applied on every run, so rotating means editing `deploy/.env` and running the script again. Passwords only travel on stdin; they never appear in arguments, output or the PostgreSQL log.

Exit codes: `0` success; `2` bad or missing `.env` or password; `3` Docker or container problem; `4` psql, SQL or `-Verify` failure; `1` anything unexpected.

The script has not been run by automation; see the manual checklist in `docs/plans/M4-1.md` section 8.
