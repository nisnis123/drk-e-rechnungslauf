"""App construction and neutral-branding upgrades retain the supported contracts."""
import unittest
from unittest.mock import patch

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from fastapi.testclient import TestClient

import test_api  # Shared isolated database fixture; no provider connections.
from app.app import app, create_app


class ApplicationTests(unittest.TestCase):
    def test_factory_has_same_routes_without_shared_overrides(self):
        fresh = create_app()
        self.assertIsNot(fresh, app)
        self.assertEqual(set(fresh.openapi()['paths']), set(app.openapi()['paths']))
        self.assertIn('/api/v1/admin/local-ai', fresh.openapi()['paths'])
        fresh.dependency_overrides[object()] = object()
        self.assertFalse(app.dependency_overrides)
        with TestClient(fresh) as client:
            response = client.get('/health')
            self.assertEqual(response.json(), {'status': 'ok'})
            self.assertEqual(response.headers['cache-control'], 'no-store')
            self.assertEqual(client.get('/api/v1/invoices/').status_code, 401)

    def test_neutral_migration_preserves_customized_appearances(self):
        from importlib.util import spec_from_file_location, module_from_spec
        from pathlib import Path
        spec = spec_from_file_location('neutral_branding', Path(__file__).resolve().parents[1] /
                                      'alembic/versions/0021_neutral_branding.py')
        migration = module_from_spec(spec)
        spec.loader.exec_module(migration)
        engine = create_engine('sqlite://')
        with engine.begin() as connection:
            connection.execute(text('CREATE TABLE branding_configuration (id INTEGER PRIMARY KEY, revision INTEGER, '
                'drk_branding BOOLEAN, background_hash TEXT, logo_light_hash TEXT, logo_dark_hash TEXT, '
                'organization_line_1 TEXT, organization_line_2 TEXT, organization_line_3 TEXT)'))
            connection.execute(text("INSERT INTO branding_configuration VALUES "
                "(1,1,true,NULL,NULL,NULL,'','',''),"
                "(2,2,true,NULL,NULL,NULL,'','',''),"
                "(3,1,true,NULL,NULL,NULL,'Example','',''),"
                "(4,1,true,NULL,'custom',NULL,'','','')"))
            with patch.object(migration, 'op', Operations(MigrationContext.configure(connection))):
                migration.upgrade()
            self.assertEqual(list(connection.execute(text('SELECT drk_branding FROM branding_configuration ORDER BY id')).scalars()), [0, 1, 1, 1])
        engine.dispose()
