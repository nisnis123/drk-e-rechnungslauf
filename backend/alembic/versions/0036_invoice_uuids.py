"""Replace invoice and supplier cancellation identities and their references."""
from alembic import op
import sqlalchemy as sa

revision = "0036_invoice_uuids"
down_revision = "0035_budget_stage_switches"
branch_labels = depends_on = None


def upgrade():
    connection = op.get_bind()
    if connection.dialect.name != "postgresql":
        raise RuntimeError("Die UUID-Migration setzt PostgreSQL voraus.")

    # The same UUIDv8 derivation redirects old links. New records use random UUIDv4.
    op.execute("""
        CREATE FUNCTION pg_temp.record_uuid(scope text, old_id text) RETURNS uuid
        LANGUAGE SQL IMMUTABLE STRICT AS $$
            SELECT (substr(hash, 1, 12) || '8' || substr(hash, 14, 3) ||
                    '8' || substr(hash, 18, 15))::uuid
            FROM (SELECT encode(sha256(convert_to('drk-invoice-uuid/v1/' ||
                         scope || '/' || old_id, 'UTF8')), 'hex') AS hash) AS digest
        $$
    """)
    identities = {"invoices": "invoice", "incoming_cancellations": "cancellation"}
    inspector = sa.inspect(connection)
    references = [
        (table, fk)
        for table in inspector.get_table_names()
        for fk in inspector.get_foreign_keys(table)
        if fk["referred_table"] in identities and fk["referred_columns"] == ["id"]
    ]

    for table, fk in references:
        op.drop_constraint(fk["name"], table, type_="foreignkey")
    for table, scope in identities.items():
        sequence = connection.scalar(sa.text("SELECT pg_get_serial_sequence(:table, 'id')"), {"table": table})
        op.alter_column(table, "id", server_default=None)
        change_column(table, "id", scope)
        if sequence:
            op.execute(f"DROP SEQUENCE {sequence}")
    for table, fk in references:
        change_column(table, fk["constrained_columns"][0], identities[fk["referred_table"]])
    for table, fk in references:
        op.create_foreign_key(fk["name"], table, fk["referred_table"],
                              fk["constrained_columns"], fk["referred_columns"], **fk["options"])

    migrate_history()
    # The former sort order is meaningless for the new UUIDs.
    op.execute("UPDATE retention_configuration SET scan_after = NULL WHERE scan_kind = 3")
    op.execute("DROP FUNCTION pg_temp.record_uuid(text, text)")


def change_column(table, column, scope):
    quoted = op.get_bind().dialect.identifier_preparer.quote(column)
    op.alter_column(table, column, existing_type=sa.Integer(), type_=sa.Uuid(),
                    postgresql_using=f"pg_temp.record_uuid('{scope}', {quoted}::text)")


def migrate_history():
    op.execute("""
        CREATE FUNCTION pg_temp.record_references(data jsonb) RETURNS jsonb
        LANGUAGE plpgsql IMMUTABLE STRICT AS $$
        DECLARE result jsonb;
        BEGIN
            CASE jsonb_typeof(data)
                WHEN 'object' THEN
                    SELECT coalesce(jsonb_object_agg(key, CASE
                        WHEN val #>> '{}' ~ '^[0-9]+$'
                             AND (key IN ('invoice_id', 'original_invoice_id') OR
                                  (key = 'target_id' AND data->>'scope' = 'invoice'))
                            THEN to_jsonb(pg_temp.record_uuid('invoice', val #>> '{}')::text)
                        WHEN val #>> '{}' ~ '^[0-9]+$' AND key IN ('case_id', 'cancellation_id', 'incoming_cancellation_id', 'duplicate_of_id')
                            THEN to_jsonb(pg_temp.record_uuid('cancellation', val #>> '{}')::text)
                        WHEN key = 'invoice_ids' AND jsonb_typeof(val) = 'array'
                            THEN (SELECT coalesce(jsonb_agg(CASE WHEN item #>> '{}' ~ '^[0-9]+$'
                                THEN to_jsonb(pg_temp.record_uuid('invoice', item #>> '{}')::text) ELSE item END
                                ORDER BY position), '[]'::jsonb)
                                FROM jsonb_array_elements(val) WITH ORDINALITY AS ids(item, position))
                        WHEN key = 'incoming_cancellation' AND val->>'id' ~ '^[0-9]+$'
                            THEN pg_temp.record_references(jsonb_set(val, '{id}',
                                to_jsonb(pg_temp.record_uuid('cancellation', val->>'id')::text)))
                        ELSE pg_temp.record_references(val) END), '{}'::jsonb)
                    INTO result FROM jsonb_each(data) AS entry(key, val);
                WHEN 'array' THEN
                    SELECT coalesce(jsonb_agg(pg_temp.record_references(val) ORDER BY position), '[]'::jsonb)
                    INTO result FROM jsonb_array_elements(data) WITH ORDINALITY AS entry(val, position);
                ELSE RETURN data;
            END CASE;
            RETURN result;
        END $$
    """)
    op.execute("""
        UPDATE audit_events
        SET data = pg_temp.record_references(CASE
                WHEN data->>'id' = entity_id AND entity_type = 'invoice'
                THEN jsonb_set(data, '{id}', to_jsonb(pg_temp.record_uuid('invoice', entity_id)::text))
                ELSE data END),
            entity_id = CASE WHEN entity_type = 'invoice' AND entity_id ~ '^[0-9]+$'
                THEN pg_temp.record_uuid('invoice', entity_id)::text ELSE entity_id END
        WHERE (entity_type = 'invoice' AND entity_id ~ '^[0-9]+$') OR
              data IS DISTINCT FROM pg_temp.record_references(data)
    """)
    op.execute("""
        UPDATE security_events SET details = pg_temp.record_references(details)
        WHERE details IS DISTINCT FROM pg_temp.record_references(details)
    """)
    op.execute("""
        UPDATE retention_holds SET target_id = pg_temp.record_uuid('invoice', target_id)::text
        WHERE scope = 'invoice' AND target_id ~ '^[0-9]+$'
    """)
    op.execute("""
        UPDATE inbox_documents SET extracted = pg_temp.record_references(extracted)
        WHERE extracted IS DISTINCT FROM pg_temp.record_references(extracted)
    """)
    op.execute("DROP FUNCTION pg_temp.record_references(jsonb)")


def downgrade():
    raise RuntimeError("Eine Rückumstellung auf numerische Rechnungs-IDs erfordert eine Sicherung.")
