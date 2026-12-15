"""Offline, fail-closed MySQL -> PostgreSQL copy with per-table semantic hashes.

Stop ALL writers before invoking. Source is read-only. Only an empty target (or
its exact migration seed) is accepted. No overwrites/retries over existing data.
Credentials come from DATABASE_URL and TARGET_DATABASE_URL, never CLI/output.
"""
import hashlib
import json
import os
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from app.migrate import migrate
from database import Base
from models import registry  # noqa: F401


def canonical(value):
    if isinstance(value, (bytes, memoryview)):
        return ["bytes", len(value), hashlib.sha256(value).hexdigest()]
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Decimal):
        return ["decimal", format(value.normalize(), "f")]
    if isinstance(value, datetime):
        if value.tzinfo:
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        return ["datetime", value.isoformat(timespec="microseconds")]
    if isinstance(value, date):
        return ["date", value.isoformat()]
    if isinstance(value, dict):
        return {key: canonical(item) for key, item in sorted(value.items())}
    if isinstance(value, list):
        return [canonical(item) for item in value]
    return value


def selection(table):
    # Raw JSON retains all numeric precision and distinguishes SQL NULL from
    # JSON null. SQLAlchemy's default JSON decoder would lose that distinction.
    return sa.select(*(sa.cast(c, sa.Text).label(c.name) if isinstance(c.type, sa.JSON) else c
                       for c in table.columns)).order_by(*table.primary_key.columns).execution_options(
                           stream_results=True, max_row_buffer=1)


def normalized(row, table):
    result = {}
    for column in table.columns:
        value = row[column.name]
        if isinstance(column.type, sa.JSON):
            value = (["sql-null"] if value is None else
                     ["json", json.loads(value, parse_float=Decimal, parse_int=Decimal)])
        # MySQL reflects BOOLEAN as TINYINT; use the application schema contract.
        elif isinstance(Base.metadata.tables[table.name].c[column.name].type, sa.Boolean):
            if value not in (None, 0, 1, False, True):
                raise RuntimeError(f"Ungültiger Boolescher Wert: {table.name}.{column.name}")
            value = None if value is None else bool(value)
        result[column.name] = canonical(value)
    return result


def digest(connection, table):
    row_hashes = []
    for row in connection.execute(selection(table)).mappings():
        row_hashes.append(hashlib.sha256(json.dumps(normalized(row, table), sort_keys=True,
                                   ensure_ascii=True, separators=(",", ":")).encode()).digest())
    # Compare multisets: DB collations can order identical primary keys differently.
    return {"rows": len(row_hashes), "sha256": hashlib.sha256(b"".join(sorted(row_hashes))).hexdigest()}


def schema(connection, *, expected=Base.metadata):
    metadata = sa.MetaData()
    metadata.reflect(connection)
    if set(metadata.tables) != {*expected.tables, "alembic_version"}:
        raise RuntimeError("Unbekannte/fehlende Tabellen; automatische Übernahme abgebrochen.")
    for table in expected.tables.values():
        if set(table.c.keys()) != set(metadata.tables[table.name].c.keys()):
            raise RuntimeError(f"Spaltenabweichung in {table.name}.")
    return metadata


def copy(source, target):
    if source.dialect.name != "mysql" or target.dialect.name != "postgresql":
        raise RuntimeError("Nur MySQL -> PostgreSQL wird unterstützt.")
    if source.scalar(sa.text("SELECT version_num FROM alembic_version")) not in {
        "0006_invoice_documents", "0007_postgresql"
    }:
        raise RuntimeError("Quelle zuerst auf den unterstützten Migrationsstand bringen.")
    if sa.inspect(target).get_table_names():
        raise RuntimeError("Zieldatenbank muss vollständig leer sein.")
    # The two supported source revisions share one schema. Compare and copy
    # while the target still has the corresponding integer keys and columns.
    migrate(target, revision="0007_postgresql")
    target_meta = sa.MetaData()
    target_meta.reflect(target)
    source_meta = schema(source, expected=target_meta)
    # Inspection opened a transaction. All copied rows commit together below.
    target.commit()
    with target.begin():
        # Only known, freshly created default configuration rows exist here.
        for name in ("app_configuration", "mailbox_configuration"):
            target.execute(target_meta.tables[name].delete())
        for table in source_meta.sorted_tables:
            if table.name == "alembic_version":
                continue
            destination = target_meta.tables[table.name]
            parents = []
            for row in source.execute(selection(table)).mappings():
                values = dict(row)
                for column in table.columns:
                    value = values[column.name]
                    if isinstance(column.type, sa.JSON):
                        values[column.name] = sa.null() if value is None else sa.cast(sa.literal(value), JSONB)
                    elif isinstance(Base.metadata.tables[table.name].c[column.name].type, sa.Boolean):
                        if value not in (None, 0, 1, False, True):
                            raise RuntimeError("Ungültiger Boolescher Quellwert.")
                        values[column.name] = None if value is None else bool(value)
                # Self-referencing organizations may have parent IDs > child ID.
                if table.name == "organizational_units" and values["parent_id"] is not None:
                    parents.append((values["id"], values["parent_id"]))
                    values["parent_id"] = None
                target.execute(destination.insert().values(**values))
            for child, parent in parents:
                target.execute(destination.update().where(destination.c.id == child).values(parent_id=parent))
            before, after = digest(source, table), digest(target, destination)
            if before != after:
                raise RuntimeError(f"Datenvergleich fehlgeschlagen: {table.name}")
        for table in target_meta.sorted_tables:
            if table.name == "alembic_version":
                continue
            for column in table.primary_key.columns:
                sequence = target.scalar(sa.text("SELECT pg_get_serial_sequence(:table, :column)"),
                                         {"table": table.name, "column": column.name})
                if sequence:
                    maximum = target.scalar(sa.select(sa.func.max(column)))
                    target.execute(sa.text("SELECT setval(CAST(:sequence AS regclass), :value, :called)"),
                                   {"sequence": sequence, "value": max(1, maximum or 0),
                                    "called": maximum is not None and maximum > 0})
        target.execute(sa.text("SET CONSTRAINTS ALL IMMEDIATE"))
    migrate(target)
    migrated = schema(target)
    return {table.name: digest(target, table) for table in migrated.sorted_tables
            if table.name != "alembic_version"}


def main():
    source_engine = sa.create_engine(os.environ["DATABASE_URL"], hide_parameters=True,
                                    isolation_level="REPEATABLE READ")
    target_engine = sa.create_engine(os.environ["TARGET_DATABASE_URL"], hide_parameters=True,
                                    connect_args={"options": "-c timezone=UTC"})
    # Failure leaves source untouched and target data rolled back. Recreate only
    # the dedicated empty target before retrying; never resume a partial import.
    with source_engine.connect() as source, target_engine.connect() as target:
        source.execute(sa.text("SET TRANSACTION READ ONLY"))
        evidence = copy(source, target)
        source.rollback()
    print(json.dumps({"verified": True, "tables": evidence}, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # SQLAlchemy errors may contain invoice values/credentials in nested
        # driver diagnostics. Do not print them to a shared terminal.
        raise SystemExit(f"Import abgebrochen ({type(exc).__name__}). Quelle unverändert.") from None
