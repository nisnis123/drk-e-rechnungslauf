"""Full cross-dialect import/rollback checks, only into assigned test databases."""
import os
import re
from unittest.mock import patch

import sqlalchemy as sa
from sqlalchemy.engine import make_url
from sqlalchemy.sql.dml import Insert

from app.transfer_postgres import copy, digest, schema


def main():
    name = os.environ.get("INTEGRITY_TEST_DB", "")
    if not re.fullmatch(r"drk_test_[a-f0-9]{16}", name):
        raise RuntimeError("Nur ausdrücklich zugewiesene Testdatenbank erlaubt.")
    url = make_url(os.environ["DATABASE_URL"])
    source_engine = sa.create_engine(url.set(drivername="mysql+pymysql", host="db", port=3306),
                                    hide_parameters=True, isolation_level="REPEATABLE READ")
    target_engine = sa.create_engine(url.set(drivername="postgresql+psycopg", host="postgres", port=5432, database=name),
                                    hide_parameters=True, connect_args={"options": "-c timezone=UTC"})
    with source_engine.connect() as source, target_engine.connect() as target:
        source.execute(sa.text("SET TRANSACTION READ ONLY"))
        if os.environ.get("INTEGRITY_TEST_MODE") == "failure":
            execute = target.execute
            def fail(statement, *args, **kwargs):
                if isinstance(statement, Insert) and statement.table.name == "invoices":
                    raise RuntimeError("Simulierter Fehler während der Datenübernahme")
                return execute(statement, *args, **kwargs)
            with patch.object(target, "execute", side_effect=fail):
                try:
                    copy(source, target)
                except RuntimeError as exc:
                    assert str(exc).startswith("Simulierter Fehler"), type(exc).__name__
                else:
                    raise AssertionError("Simulierter Fehler wurde nicht ausgelöst.")
            metadata = sa.MetaData()
            metadata.reflect(target)
            for table in metadata.sorted_tables:
                expected = 1 if table.name in {"alembic_version", "app_configuration", "mailbox_configuration"} else 0
                assert target.scalar(sa.select(sa.func.count()).select_from(table)) == expected
            print("PASS: Importfehler rollt sämtliche übernommenen Zeilen zurück; nur frische Schema-Startwerte bleiben.")
        else:
            evidence = copy(source, target)
            target_meta = schema(target)
            assert evidence == {name: digest(target, target_meta.tables[name]) for name in evidence}
            try:
                copy(source, target)
            except RuntimeError as exc:
                assert "vollständig leer" in str(exc), type(exc).__name__
            else:
                raise AssertionError("Vorhandenes Ziel wurde nicht geschützt.")
            assert evidence == {name: digest(target, target_meta.tables[name]) for name in evidence}
            print(f"PASS: Streaming-Import aller {len(evidence)} Tabellen exakt; erneuter Import ohne Datenänderung verweigert.")
        source.rollback()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit("Transferprüfung fehlgeschlagen: " + type(exc).__name__) from None
