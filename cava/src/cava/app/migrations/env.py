from alembic import context
from sqlalchemy import Connection

# The single Alembic environment of every bounded context; cava.app.database.upgrade_database
# hands it an open connection and the version folder of each context.


def run_migrations_online() -> None:
    connection: Connection = context.config.attributes["connection"]
    context.configure(connection=connection, target_metadata=None, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    raise RuntimeError("offline migrations are not supported")
run_migrations_online()
