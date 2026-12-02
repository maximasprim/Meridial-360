"""Feedlot: reverse a sale / cull / death, with an append-only history of what was reversed.

Revision ID: 0062
Revises: 0061

  * feedlot_exit_reversals: one row per reversed exit (append-only, same trigger as the other history tables). It keeps the
    exit exactly as it was (type, date, weight, price, amount, customer, sale batch) plus who reversed it, when and why.
    It also remembers which production cycle the exit belonged to, so the ORIGINAL ledger rows and their reversing rows
    keep resolving to that same cycle after the exit row itself is gone (see cycles/resolve.py).
  * uq_fin_tx_feedlot_sale_void / uq_acct_entry_feedlot_sale_void: a sale can be reversed in the ledger at most once, enforced
    by the database like the sale's own posting (0036). Created only when existing data has no duplicates.

Additive only: nothing existing is modified or deleted. Downgrade drops the table and the two indexes (the reversal history
is lost; ledger rows already written stay, as the ledger is append-only).
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0062"
down_revision = "0061"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "feedlot_exit_reversals",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("exit_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("animal_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("intake_batch_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("production_cycle_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("sale_batch_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("exit_type", sa.String(16), nullable=False),
        sa.Column("exit_date", sa.Date, nullable=False),
        sa.Column("exit_weight_kg", sa.Numeric(8, 2), nullable=True),
        sa.Column("price_per_kg", sa.Numeric(10, 2), nullable=True),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("customer_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("salesperson", sa.String(120), nullable=True),
        sa.Column("exit_reason", sa.String(255), nullable=True),
        sa.Column("restored_status", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False, server_default="reversed"),
        sa.Column("reversed_by", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_feedlot_exit_reversals_organization_id", "feedlot_exit_reversals", ["organization_id"])
    op.create_index("ix_feedlot_exit_reversals_exit_id", "feedlot_exit_reversals", ["exit_id"])
    op.create_index("ix_feedlot_exit_reversals_animal_id", "feedlot_exit_reversals", ["animal_id"])
    op.execute("""
        CREATE TRIGGER feedlot_exit_reversals_append_only
        BEFORE UPDATE OR DELETE ON feedlot_exit_reversals
        FOR EACH ROW EXECUTE FUNCTION reject_audit_log_mutation();
    """)
    op.execute("""
        DO $$ BEGIN
          IF NOT EXISTS (SELECT 1 FROM finance_transactions WHERE reference_type = 'feedlot_sale_void'
                         GROUP BY organization_id, reference_id HAVING count(*) > 1) THEN
            CREATE UNIQUE INDEX IF NOT EXISTS uq_fin_tx_feedlot_sale_void
              ON finance_transactions (organization_id, reference_id) WHERE reference_type = 'feedlot_sale_void';
          END IF;
        END $$;
    """)
    op.execute("""
        DO $$ BEGIN
          IF NOT EXISTS (SELECT 1 FROM account_entries WHERE reference_type = 'feedlot_sale_void'
                         GROUP BY organization_id, reference_id HAVING count(*) > 1) THEN
            CREATE UNIQUE INDEX IF NOT EXISTS uq_acct_entry_feedlot_sale_void
              ON account_entries (organization_id, reference_id) WHERE reference_type = 'feedlot_sale_void';
          END IF;
        END $$;
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_acct_entry_feedlot_sale_void;")
    op.execute("DROP INDEX IF EXISTS uq_fin_tx_feedlot_sale_void;")
    op.execute("DROP TRIGGER IF EXISTS feedlot_exit_reversals_append_only ON feedlot_exit_reversals;")
    op.drop_table("feedlot_exit_reversals")
