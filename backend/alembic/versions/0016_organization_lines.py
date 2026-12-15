"""Explicit sender lines; preserve existing names without guessing word breaks."""
from alembic import op
import sqlalchemy as sa

revision = "0016_organization_lines"
down_revision = "0015_budget_bookings"
branch_labels = depends_on = None


def upgrade():
    op.alter_column("branding_configuration", "organization_name",
                    new_column_name="organization_line_1", existing_type=sa.String(100))
    for number in (2, 3):
        op.add_column("branding_configuration", sa.Column(
            f"organization_line_{number}", sa.String(100), nullable=False, server_default=""))


def downgrade():
    # Never silently discard the second/third lines on a downgrade.
    count = op.get_bind().execute(sa.text("SELECT count(*) FROM branding_configuration "
        "WHERE organization_line_2 <> '' OR organization_line_3 <> ''")).scalar()
    if count:
        raise RuntimeError("Vor dem Downgrade den Organisationsnamen auf eine Zeile zusammenführen.")
    for number in (3, 2):
        op.drop_column("branding_configuration", f"organization_line_{number}")
    op.alter_column("branding_configuration", "organization_line_1",
                    new_column_name="organization_name", existing_type=sa.String(100))
