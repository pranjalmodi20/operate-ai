from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class UnsafeRuntimeRole(SQLAlchemyError):
    """Runtime connections must use an account subject to row-level security."""


def check_runtime_role(connection, _record):
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR EXISTS (
              SELECT FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
              WHERE n.nspname = 'public' AND c.relrowsecurity
                AND pg_has_role(session_user, c.relowner, 'MEMBER')
            )
            FROM pg_roles r WHERE r.rolname = session_user
        """)
        row = cursor.fetchone()
    connection.rollback()
    if row is None or row[0]:
        raise UnsafeRuntimeRole("Configure a restricted PostgreSQL runtime role.")


def check_worker_role(connection, _record):
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT has_any_column_privilege('public.approval_decisions', 'INSERT,UPDATE')
                OR has_table_privilege('public.approval_decisions', 'DELETE,TRUNCATE')
        """)
        allowed_to_decide = cursor.fetchone()[0]
    connection.rollback()
    if allowed_to_decide:
        raise UnsafeRuntimeRole("Worker roles must have read-only access to reviewer decisions.")


def create_database_engine(
    database_url: str, *, require_rls: bool = False, forbid_approval_decisions: bool = False
) -> Engine:
    engine = create_engine(
        database_url,
        pool_pre_ping=True,
        pool_timeout=3,
        connect_args={"connect_timeout": 3, "options": "-c statement_timeout=3000"},
        hide_parameters=True,
    )
    if require_rls:
        event.listen(engine, "connect", check_runtime_role)
    if forbid_approval_decisions:
        event.listen(engine, "connect", check_worker_role)
    return engine


def check_connection(engine: Engine) -> None:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1")).scalar_one()
