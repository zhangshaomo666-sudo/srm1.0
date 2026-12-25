"""SQLite sessions with foreign key enforcement and atomic transactions."""

from sqlalchemy import create_engine, event, inspect
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable


class Base(DeclarativeBase):
    pass


def create_db_engine(database_url: str):
    options = {"connect_args": {"check_same_thread": False, "timeout": 30}}
    if database_url.endswith(":memory:"):
        options["poolclass"] = StaticPool
    engine = create_engine(database_url, **options)

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    return engine


def create_tables(engine):
    from backend.models import AuditLog
    with engine.begin() as connection:
        # Serialize startup migrations, including when two workers start together.
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        Base.metadata.create_all(connection)
        schema = inspect(connection)
        for table, column, definition in (
            ("suppliers", "sub_category", "VARCHAR(100)"),
            ("supplier_items", "completion_time_metric", "VARCHAR(200)"),
        ):
            if column not in {entry["name"] for entry in schema.get_columns(table)}:
                connection.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        if "switch_token_id" not in {column["name"] for column in schema.get_columns("audit_logs")}:
            # Expand the target constraint while preserving audit IDs and historical values.
            audit_table = AuditLog.__table__
            original = ", ".join(column.name for column in audit_table.columns if column.name != "switch_token_id")
            connection.exec_driver_sql("ALTER TABLE audit_logs RENAME TO audit_logs_before_switch")
            connection.execute(CreateTable(audit_table))
            connection.exec_driver_sql(
                f"INSERT INTO audit_logs ({original}) SELECT {original} FROM audit_logs_before_switch"
            )
            connection.exec_driver_sql("DROP TABLE audit_logs_before_switch")
            for index in audit_table.indexes:
                index.create(connection)


def make_session_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)
