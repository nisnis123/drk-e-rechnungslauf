"""Explicit, serialized schema migration; never stamp unknown schemas."""
import argparse
import importlib.util
from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Index, MetaData, Table, inspect, text

from database import engine

ROOT = Path(__file__).resolve().parents[1]


def legacy_metadata():
    # The immutable baseline revision is also the adoption contract.
    spec = importlib.util.spec_from_file_location(
        "legacy_schema", ROOT / "alembic/versions/0001_baseline.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    metadata = MetaData()

    class CollectSchema:
        def create_table(self, name, *columns, **kwargs):
            return Table(name, metadata, *columns, **kwargs)

        def create_index(self, name, table, columns, **kwargs):
            return Index(name, *(metadata.tables[table].c[col] for col in columns), **kwargs)

        def f(self, name):
            return name

    module.op = CollectSchema()
    module.upgrade()
    return metadata


def migrate(connection, *, adopt_legacy=False, revision="head"):
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    config.attributes["connection"] = connection
    tables = set(inspect(connection).get_table_names())
    if "alembic_version" not in tables and tables:
        if not adopt_legacy:
            raise RuntimeError(
                "Bestehendes unversioniertes Schema. Zuerst Backup erstellen, "
                "dann explizit mit --adopt-legacy prüfen und übernehmen."
            )
        changes = compare_metadata(MigrationContext.configure(
            connection, opts={"compare_type": True}), legacy_metadata())
        if changes:
            raise RuntimeError(
                "Das vorhandene Schema weicht vom unterstützten Ausgangsstand ab. "
                "Übernahme abgebrochen; Schema separat prüfen."
            )
        connection.commit()
        command.stamp(config, "0001_baseline")
        connection.commit()
    connection.commit()
    command.upgrade(config, revision)
    connection.commit()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--adopt-legacy", action="store_true")
    args = parser.parse_args()
    with engine.connect() as connection:
        is_mysql = connection.dialect.name == "mysql"
        is_postgres = connection.dialect.name == "postgresql"
        if is_mysql:
            if connection.scalar(text("SELECT GET_LOCK('drk_schema_migration', 30)")) != 1:
                raise RuntimeError("Eine andere Migration läuft bereits.")
            connection.commit()
        if is_postgres:
            if not connection.scalar(text("SELECT pg_try_advisory_lock(1146243913, 1)")):
                raise RuntimeError("Eine andere Migration läuft bereits.")
            connection.commit()
        try:
            migrate(connection, adopt_legacy=args.adopt_legacy)
        except BaseException:
            connection.rollback()
            raise
        finally:
            if is_mysql:
                connection.execute(text("SELECT RELEASE_LOCK('drk_schema_migration')"))
                connection.commit()
            if is_postgres:
                connection.execute(text("SELECT pg_advisory_unlock(1146243913, 1)"))
                connection.commit()


if __name__ == "__main__":
    main()
