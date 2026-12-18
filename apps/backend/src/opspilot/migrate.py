"""Explicit development database initialization and upgrades."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, create_engine
from sqlalchemy.schema import CreateSchema

from .config import read_settings


def configuration(conn: Connection) -> Config:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).with_name("migrations")))
    config.attributes.update(
        connection=conn,
        schema=conn.get_execution_options().get("schema_translate_map", {}).get(None),
    )
    return config


def require_current(conn: Connection) -> None:
    config = configuration(conn)
    version = MigrationContext.configure(
        conn, opts={"version_table_schema": config.attributes["schema"]}
    )
    if version.get_current_revision() != ScriptDirectory.from_config(config).get_current_head():
        raise RuntimeError("Database revision mismatch. Run the reviewed migration before startup.")


def migrate(conn: Connection, target: str = "head") -> None:
    config = configuration(conn)
    if target == "head":
        command.upgrade(config, target)
    elif target == "0001":
        command.downgrade(config, target)
    else:
        raise ValueError("Unsupported target")


def main() -> None:
    settings = read_settings()
    schema = "opspilot_dev" if settings.feishu_enabled else "opspilot_local"
    engine = create_engine(
        settings.database_url.get_secret_value(),
        hide_parameters=True,
        execution_options={"schema_translate_map": {None: schema}},
    )
    try:
        with engine.begin() as conn:
            conn.execute(CreateSchema(schema, if_not_exists=True))
            migrate(conn)
            require_current(conn)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
