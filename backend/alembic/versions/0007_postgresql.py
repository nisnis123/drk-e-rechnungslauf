"""PostgreSQL document metadata uses JSONB; original files remain bytea.

No data/schema change on existing MySQL installations. The ordered revisions
also initialize a new PostgreSQL database before the verified cross-DB import.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0007_postgresql"
down_revision = "0006_invoice_documents"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    if connection.dialect.name != "postgresql":
        return
    columns = {
        "audit_events": ["data"], "mail_outbox": ["recipients", "provider_reference"],
        "workflows": ["auth_rules"],
        "app_configuration": ["active_provider", "candidate_provider", "organization"],
        "user_identities": ["local_roles"], "browser_sessions": ["provider_roles"],
        "login_attempts": ["proof"], "scim_users": ["name", "emails"],
        "scim_groups": ["mapped_roles"], "security_events": ["details"],
        "mailbox_configuration": ["active", "candidate"], "inbox_documents": ["extracted"],
        "invoices": ["document_data", "validation_report"],
    }
    for table, names in columns.items():
        for name in names:
            op.alter_column(table, name, type_=JSONB(), existing_type=sa.JSON(),
                            postgresql_using=f'"{name}"::jsonb')
    # Deterministic, exact OIDC subject equality, independent of database locale.
    op.alter_column("user_identities", "subject", type_=sa.String(255, collation="C"))


def downgrade():
    raise RuntimeError("Geprüfte Sicherung wiederherstellen; keine destruktive Rückmigration.")
