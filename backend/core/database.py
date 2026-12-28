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


def rebuild_table(connection, table, replacements=None):
    temporary = f"{table.name}_srm_upgrade"
    ddl = str(CreateTable(table).compile(dialect=connection.dialect))
    connection.exec_driver_sql(ddl.replace(f"CREATE TABLE {table.name} ", f"CREATE TABLE {temporary} ", 1))
    names = {column["name"] for column in inspect(connection).get_columns(table.name)}
    fields = [column.name for column in table.columns if column.name in names]
    expressions = [(replacements or {}).get(field, field) for field in fields]
    connection.exec_driver_sql(
        f"INSERT INTO {temporary} ({', '.join(fields)}) SELECT {', '.join(expressions)} FROM {table.name}"
    )
    connection.exec_driver_sql(f"DROP TABLE {table.name}")
    connection.exec_driver_sql(f"ALTER TABLE {temporary} RENAME TO {table.name}")
    for index in table.indexes:
        index.create(connection)


def create_tables(engine):
    from backend.core.organization import migrate_personnel
    from backend.models import AuditLog, Supplier, SupplierFollowup, User
    with engine.connect() as connection:
        # SQLite table rebuilds require foreign keys disabled on this connection
        # only. Validate the complete schema before committing and restore the setting.
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        # Serialize startup migrations, including when two workers start together.
        try:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            Base.metadata.create_all(connection)
            schema = inspect(connection)
            for table, column, definition in (
                ("suppliers", "sub_category", "VARCHAR(100)"),
                ("supplier_items", "completion_time_metric", "VARCHAR(200)"),
                ("suppliers", "last_followup_at", "DATETIME"),
            ):
                if column not in {entry["name"] for entry in schema.get_columns(table)}:
                    connection.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                    if column == "last_followup_at":
                        connection.exec_driver_sql(
                            "UPDATE suppliers SET last_followup_at=(SELECT MAX(followup_date) "
                            "FROM supplier_followups WHERE supplier_id=suppliers.id)"
                        )
            definitions = dict(connection.exec_driver_sql("SELECT name, sql FROM sqlite_master WHERE type='table'").all())
            if "'demo_switch_token'" not in definitions["audit_logs"]:
                rebuild_table(connection, AuditLog.__table__)
            merged_stage = "'初次寻源'"
            if merged_stage in definitions["suppliers"] or "'硬件设备'" not in definitions["suppliers"]:
                rebuild_table(connection, Supplier.__table__, {
                    "stage": f"CASE WHEN stage={merged_stage} THEN '资质初审' ELSE stage END",
                })
            if merged_stage in definitions["supplier_followups"]:
                rebuild_table(connection, SupplierFollowup.__table__, {
                    "stage_after": f"CASE WHEN stage_after={merged_stage} THEN '资质初审' ELSE stage_after END",
                })
            if "'ai_expert'" not in definitions["users"]:
                rebuild_table(connection, User.__table__)
                migrate_personnel(connection)
            if connection.exec_driver_sql("PRAGMA foreign_key_check").first() is not None:
                raise RuntimeError("SRM migration failed foreign-key validation")
            connection.commit()
        finally:
            connection.rollback()
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")


def make_session_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)
