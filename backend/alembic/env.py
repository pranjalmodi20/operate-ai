from sqlalchemy import create_engine, text
from sqlalchemy.dialects.postgresql.base import ischema_names
from sqlalchemy.pool import NullPool

from alembic import context
from app.core.config import Settings
from app.persistence.integrations import Base
from app.persistence.rag import Vector

ischema_names["vector"] = Vector

settings = Settings()
target_metadata = Base.metadata
database_url = (settings.migration_database_url or settings.database_url).get_secret_value()

if context.is_offline_mode():
    context.configure(
        url=database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(database_url, poolclass=NullPool, hide_parameters=True)
    try:
        with engine.begin() as connection:
            if settings.app_env == "production":
                can_backfill = connection.scalar(
                    text(
                        "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user"
                    )
                )
                if not can_backfill:
                    raise RuntimeError("Production migrations require a dedicated RLS bypass role.")
                connection.execute(text("SET LOCAL lock_timeout = '5s'"))
                locked = connection.scalar(text("SELECT pg_try_advisory_xact_lock(1827029425)"))
                if not locked:
                    raise RuntimeError("Another Operate AI migration is active.")
            context.configure(connection=connection, target_metadata=target_metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()
