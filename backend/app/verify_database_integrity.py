"""Integration checks only against a freshly allocated drk_test_* database."""
import os
import re
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, text, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

import database
from app.migrate import migrate
from core.config import settings

name = os.environ.get("INTEGRITY_TEST_DB", "")
if not re.fullmatch(r"drk_test_[a-f0-9]{16}", name):
    raise RuntimeError("Integrationstest benötigt eine ausdrücklich zugewiesene Testdatenbank.")
url = make_url(os.environ["DATABASE_URL"]).set(database=name)
if os.environ.get("INTEGRITY_TEST_BACKEND") == "postgresql":
    url = url.set(drivername="postgresql+psycopg", host="postgres", port=5432)
elif os.environ.get("INTEGRITY_TEST_BACKEND") == "mysql":
    url = url.set(drivername="mysql+pymysql", host="db", port=3306)
database.engine = create_engine(url, hide_parameters=True,
    connect_args={"options": "-c timezone=UTC"} if url.get_backend_name() == "postgresql" else {})
database.SessionLocal = sessionmaker(bind=database.engine)

from app.app import app
from core.security import valid_access_token
from models.audit import AuditEvent, BudgetEntry
from models.budget import Budget
from models.invoice import Invoice
from models.organizational_unit import OrganizationalUnit
from models.user import User
from models.workflows import Workflows


def invoice_documents(connection):
    from core.invoice_ids import migrated_record_uuid
    return {
        migrated_record_uuid('invoice', id) if isinstance(id, int) else str(id):
        (number, version, pdf, xml)
        for id, number, version, pdf, xml in connection.execute(text(
            'SELECT id, invoice_number, version, md5(file_blob), md5(xml_blob) FROM invoices'))
    }


def allocation_times(connection):
    from core.invoice_ids import migrated_record_uuid
    return {
        (migrated_record_uuid('invoice', invoice_id) if isinstance(invoice_id, int) else str(invoice_id), budget_id):
        tuple(value.astimezone(timezone.utc).replace(tzinfo=None) if value is not None and value.tzinfo else value
              for value in (approved_at, lead_approved_at))
        for invoice_id, budget_id, approved_at, lead_approved_at in connection.execute(text(
            'SELECT invoice_id, budget_id, approved_at, lead_approved_at FROM invoice_budget_allocations'))
    }


# This suite seeds signed invoices and monthly summaries for calendar year 2026.
@patch('core.budget_year.today', new=lambda: datetime(2026, 12, 31).date())
def run():
    restore = os.environ["INTEGRITY_TEST_MODE"] == "restore"
    with database.engine.connect() as connection:
        before = connection.scalar(text("SELECT COUNT(*) FROM invoices")) if restore else 0
        approval_times = originals = None
        if restore and inspect(connection).has_table('invoice_budget_allocations'):
            originals = invoice_documents(connection)
            approval_times = allocation_times(connection)
            last_event = connection.scalar(text("SELECT coalesce(max(id), 0) FROM audit_events"))
        migrate(connection, adopt_legacy=restore)
        if approval_times is not None:
            assert approval_times == allocation_times(connection), 'Freigabezeitpunkte wurden verändert.'
            # Only the new, system-audited switch from debit to transfer advances a version.
            for key, data, actor in connection.execute(text(
                    "SELECT entity_id, data, actor_id FROM audit_events WHERE id > :previous "
                    "AND entity_type = 'invoice' AND action = 'payment.method_migrated'"), {'previous': last_event}):
                number, version, pdf, xml = originals[key]
                assert actor is None and data['previous_payment_method'] == 'direct_debit'
                assert data['payment_method'] == 'transfer' and data['version'] == version + 1
                originals[key] = (number, version + 1, pdf, xml)
            assert originals == invoice_documents(connection), 'Rechnungsnummern, Versionen oder Originaldateien wurden verändert.'
        from core.invoice_identity import IDENTITY_FIELDS, number_identity
        rows = connection.execute(text('SELECT id, number_identity, ' + ', '.join(IDENTITY_FIELDS) + ' FROM invoices')).mappings()
        for row in rows:
            assert row['number_identity'] == number_identity(**{key: row[key] for key in IDENTITY_FIELDS}), row['id']
        from alembic.config import Config
        from alembic.script import ScriptDirectory
        from app.migrate import ROOT
        config = Config(str(ROOT / "alembic.ini"))
        config.set_main_option("script_location", str(ROOT / "alembic"))
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == ScriptDirectory.from_config(config).get_current_head()
        assert connection.scalar(text("SELECT COUNT(*) FROM invoices")) == before
        migrate(connection)  # Applying the same version twice must be harmless.
        if database.engine.dialect.name == "postgresql":
            assert connection.scalar(text("SHOW timezone")) == "UTC"
            assert connection.execute(text("SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication FROM pg_roles WHERE rolname=current_user")).one() == (False, False, False, False)
            from alembic.autogenerate import compare_metadata
            from alembic.migration import MigrationContext
            differences = compare_metadata(MigrationContext.configure(connection, opts={"compare_type": True}), database.Base.metadata)
            assert not differences, differences
            from sqlalchemy.dialects.postgresql import JSONB, BYTEA
            columns = {c["name"]: c for c in inspect(connection).get_columns("invoices")}
            assert isinstance(columns["document_data"]["type"], JSONB)
            assert isinstance(columns["validation_report"]["type"], JSONB)
            assert isinstance(columns["file_blob"]["type"], BYTEA)
            # Actual migration entry point must reject another session's lock.
            connection.execute(text("SELECT pg_advisory_lock(1146243913, 1)"))
            connection.commit()
            try:
                from app import migrate as migration
                with patch.object(migration, "engine", database.engine), patch("sys.argv", ["migrate"]):
                    try:
                        migration.main()
                    except RuntimeError:
                        pass
                    else:
                        raise AssertionError("Parallele Migration wurde nicht gesperrt.")
            finally:
                connection.execute(text("SELECT pg_advisory_unlock(1146243913, 1)"))
                connection.commit()
            print("PASS: PostgreSQL-Schema ohne Modelldrift, JSONB/bytea, UTC, eingeschränkte Rolle und Migrationssperre.")
    if restore:
        if os.environ.get("INTEGRITY_COMPARE_MANIFEST"):
            from app.transfer_postgres import schema, digest
            expected = json.loads(open(os.environ["INTEGRITY_COMPARE_MANIFEST"]).read())["tables"]
            with database.engine.connect() as connection:
                metadata = schema(connection)
                actual = {name: digest(connection, metadata.tables[name]) for name in expected}
                assert actual == expected, "Restore weicht vom geprüften Datenbestand ab."
            print(f"PASS: Restore stimmt für alle {len(actual)} Tabellen einschließlich Originaldateien exakt überein.")
        print(f"PASS: Backup wiederhergestellt und migriert; {before} Belege erhalten; zweiter Lauf unverändert.")
        return
    if os.environ["INTEGRITY_TEST_MODE"] == "bootstrap":
        from app.seed_local import seed
        seed()
        with database.SessionLocal() as db:
            before = (db.query(User).count(), db.query(Budget).count(), db.query(Invoice).count())
            balances = [(b.id, b.remaining_amount, b.outgoing_amount) for b in db.query(Budget).order_by(Budget.id)]
        seed()
        with database.SessionLocal() as db:
            assert before == (5, 2, 0)
            assert before == (db.query(User).count(), db.query(Budget).count(), db.query(Invoice).count())
            assert balances == [(b.id, b.remaining_amount, b.outgoing_amount) for b in db.query(Budget).order_by(Budget.id)]
        print("PASS: Erstinstallation mit fünf Benutzern und zwei Budgets; keine unsignierten Rechnungsprozesse, zweiter Start unverändert.")
        return
    with database.SessionLocal() as db:
        db.add(User(id=1, keycloak_id="test-treasurer", username="treasurer",
                    email="treasurer@example.org", is_active=True))
        db.add(OrganizationalUnit(id=1, name="Synthetic",
            created_at=datetime(2026, 10, 20, 18, 0, tzinfo=timezone(timedelta(hours=-7)))))
        db.flush()
        db.add(Budget(id=1, name="Synthetic", org_unit_id=1, total_amount=Decimal("10000"),
                      remaining_amount=Decimal("10000"), outgoing_amount=0,
                      start_date=datetime(2026, 1, 1), end_date=datetime(2026, 12, 31)))
        db.commit()
        if database.engine.dialect.name == "postgresql":
            # Explicit fixture IDs do not advance PostgreSQL sequences.
            for table in ("users", "organizational_units", "budgets"):
                db.execute(text("SELECT setval(pg_get_serial_sequence(:table, 'id'), 1)"), {"table": table})
            db.commit()
        assert db.get(OrganizationalUnit, 1).created_at == datetime(2026, 10, 21, 1, 0)
    from core.browser_sessions import create_session, new_identity
    from core.oidc import ProviderInput, provider_from_input
    from models.identity import AppConfiguration
    from fastapi import Response
    from processes.store import create_draft, activate
    import time
    with database.SessionLocal() as db:
        config = db.get(AppConfiguration, 1)
        config.active_provider = provider_from_input(ProviderInput(kind='keycloak', label='Synthetic test',
            issuer=settings.KEYCLOAK_ISSUER, client_id=settings.KEYCLOAK_CLIENT_ID))
        identity = new_identity(db, config.active_provider, 'test-treasurer', db.get(User, 1), roles=['treasurer', 'admin'])
        version = create_draft(db, 1)
        activate(db, version, identity, int(time.time()))
        response = Response()
        create_session(db, identity, config.active_provider, {'roles': []},
                       {'refresh_token': 'test-only', 'expires_in': 300}, response)
        cookie = response.headers['set-cookie'].split(';')[0]
        db.commit()
    client = TestClient(app, base_url=settings.APP_PUBLIC_URL, raise_server_exceptions=False,
                        headers={'Origin': settings.APP_PUBLIC_URL, 'Cookie': cookie})

    for direction, field, amount in [('incoming', 'aggregated_total_amount', '10000'),
                                     ('outgoing', 'aggregated_outgoing_amount', '0')]:
        path = f'/api/v1/dashboard/budgets-{direction}-by-month'
        result = client.get(path)
        assert result.status_code == 200, (path, result.status_code, result.text)
        month, = result.json()
        assert (month['year'], month['month_number'], month['month_name']) == (2026, 1, 'January'), month
        assert Decimal(str(month[field])) == Decimal(amount), month
    print("PASS: Beide Monatsübersichten liefern Jahr, Monatsnummer, Monatsnamen und Beträge.")

    from app.verify_database_notifications import verify_diagnostics
    verify_diagnostics(client)

    def create(index):
        return client.post("/api/v1/invoices/", json={
            "invoice_number": f"CONCURRENT-{index}", "description": "Synthetic",
            "currency": "EUR", "supplier_name": "Synthetic supplier", "invoice_date": "2026-10-22",
            "amount": "0.10", "budget_id": 1, "is_outgoing": False,
        })

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(create, range(12)))
    assert all(r.status_code == 201 for r in results), [(r.status_code, r.text) for r in results]
    with database.SessionLocal() as db:
        assert db.get(Budget, 1).remaining_amount == Decimal("9998.80")
        assert db.query(func.sum(BudgetEntry.incoming_delta)).scalar() == Decimal("1.20")
    print("PASS: 12 parallele Rechnungsanlagen, exakter Saldo und vollständiges Buchungsjournal.")

    invoice_id = results[0].json()["id"]
    def edit(amount):
        return client.put(f"/api/v1/invoices/{invoice_id}", json={"amount": amount},
                          headers={"If-Match": "1"})
    with ThreadPoolExecutor(max_workers=2) as pool:
        edits = list(pool.map(edit, ["1.10", "2.10"]))
    assert sorted(r.status_code for r in edits) == [200, 409], [r.text for r in edits]
    print("PASS: Gleichzeitige Bearbeitung derselben Version liefert einmal Erfolg und einmal Konflikt.")

    invoice_id = results[1].json()["id"]
    with database.SessionLocal() as db:
        from models.user_org_unit import UserOrgUnit
        db.add(UserOrgUnit(user_id=1, org_unit_id=1, responsible=True))
        step = db.query(Workflows).filter_by(invoice_id=invoice_id, completed=False).order_by(Workflows.step_position).first()
        step_id, step_position = step.step_id, step.step_position
        db.commit()
    def approve(_):
        return client.post(f"/api/v1/workflows/invoice/{invoice_id}/execute", json={
            "expected_invoice_version": 1, "expected_step_id": step_id,
            "expected_step_position": step_position,
        })
    with ThreadPoolExecutor(max_workers=2) as pool:
        approvals = list(pool.map(approve, range(2)))
    assert sorted(r.status_code for r in approvals) == [200, 409], [r.text for r in approvals]
    with database.SessionLocal() as db:
        assert db.query(Workflows).filter_by(invoice_id=invoice_id, completed=True).count() == 1
    print("PASS: Gleichzeitige Freigabe führt genau einen Schritt aus.")

    with database.SessionLocal() as db:
        counts = (db.query(Invoice).count(), db.query(BudgetEntry).count(), db.query(AuditEvent).count())
        balance = db.get(Budget, 1).remaining_amount
    with patch("api.invoices.Workflow.init", side_effect=RuntimeError("Synthetic rollback test")):
        assert create("rollback").status_code == 500
    with database.SessionLocal() as db:
        assert counts == (db.query(Invoice).count(), db.query(BudgetEntry).count(), db.query(AuditEvent).count())
        assert db.get(Budget, 1).remaining_amount == balance
        try:
            db.execute(text("DELETE FROM users WHERE id=1"))
            db.commit()
        except IntegrityError:
            db.rollback()
        else:
            raise AssertionError("Belegersteller wurde trotz Rechnungsverweis gelöscht.")
    print("PASS: Fehler rollt Rechnung, Budget und Audit gemeinsam zurück; Fremdschlüssel schützt Belegersteller.")
    from app.verify_database_outgoing import verify as verify_outgoing
    verify_outgoing()
    client.close()
    app.dependency_overrides.clear()
    from app.verify_database_scim import verify
    verify()
    from app.verify_database_mailbox import verify as verify_mailbox
    verify_mailbox()
    from app.verify_database_ai import verify as verify_ai
    verify_ai()
    from app.verify_database_processes import verify as verify_processes
    verify_processes()
    from app.verify_database_letterhead import verify as verify_letterhead
    verify_letterhead()
    from app.verify_database_bookings import verify as verify_bookings
    verify_bookings()
    from app.verify_database_notifications import verify as verify_notifications
    verify_notifications()
    from app.verify_database_retention import verify as verify_retention
    verify_retention()
    from app.verify_database_inbox_bundles import verify as verify_inbox_bundles
    verify_inbox_bundles()
    from app.verify_database_review_improvements import verify as verify_review_improvements
    verify_review_improvements()
    from app.verify_database_budget_monitoring import verify as verify_budget_monitoring
    verify_budget_monitoring()
    from app.verify_database_budget_year import verify as verify_budget_year
    verify_budget_year()


if __name__ == "__main__":
    run()
