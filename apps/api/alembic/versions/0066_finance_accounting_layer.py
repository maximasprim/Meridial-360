"""Finance accounting layer: stock-cost links, cost reviews, owner's equity entries.

Revision ID: 0066
Revises: 0065

Three new tables and no change to any existing table, so every existing report, query and test keeps working:

  * finance_stock_links     one row per ledger expense that was produced by using up stock (consumption, wastage,
                            expiry). It ties the expense to the stock movement that caused it, and records whether the
                            cost was ESTIMATED (FIFO) because the caller gave none. The ledger and the stock ledger are
                            append-only, so this link lives beside them instead of as a new column on them.
  * stock_cost_reviews      "this estimated cost has been confirmed or corrected" - at most one per movement. A
                            correction also points at the adjusting ledger row it created.
  * finance_equity_entries  owner's opening balance, capital introduced and drawings: the money that moves in and out of
                            the business without being income or expense. Needed for a balance sheet that makes sense.

All three are append-only (same trigger function as the rest of the ledgers, which also lets an organisation purge
delete them).

Backfill: before this migration the expense for a stock movement was written by an event handler with the description
"<movement_type> of <item name>" and the amount quantity x unit_cost. Existing expenses are paired with their movement by
that description and amount, in the order they were created, so history is linked too. Rows that cannot be paired are
simply left unlinked (they are treated as ordinary cash expenses in the formal accounts, as before). History is never
flagged "estimated": whether a cost was typed in or estimated was not kept at the time.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0066"
down_revision = "0065"
branch_labels = None
depends_on = None


# Pairs existing stock-usage expenses with their movements (see the module docstring). A module constant so a test can run
# exactly what the migration runs.
BACKFILL_SQL = """
        INSERT INTO finance_stock_links (id, organization_id, finance_transaction_id, stock_movement_id, cost_estimated)
        SELECT gen_random_uuid(), m.organization_id, f.id, m.id, false
        FROM (
            SELECT sm.id, sm.organization_id,
                   sm.movement_type || ' of ' || ii.name AS descr,
                   round(abs(sm.quantity) * sm.unit_cost, 2) AS amt,
                   row_number() OVER (
                       PARTITION BY sm.organization_id, sm.movement_type || ' of ' || ii.name, round(abs(sm.quantity) * sm.unit_cost, 2)
                       ORDER BY sm.created_at, sm.id) AS rn
            FROM stock_movements sm
            JOIN inventory_items ii ON ii.id = sm.item_id
            WHERE sm.movement_type IN ('consumption', 'wastage', 'expired') AND sm.unit_cost IS NOT NULL
        ) m
        JOIN (
            SELECT ft.id, ft.organization_id, ft.description AS descr, ft.amount AS amt,
                   row_number() OVER (
                       PARTITION BY ft.organization_id, ft.description, ft.amount
                       ORDER BY ft.created_at, ft.id) AS rn
            FROM finance_transactions ft
            WHERE ft.transaction_type = 'expense' AND ft.reference_type IN ('animal', 'manual')
        ) f ON f.organization_id = m.organization_id AND f.descr = m.descr AND f.amt = m.amt AND f.rn = m.rn
    """


def _append_only(table: str) -> None:
    op.execute(f"""
        CREATE TRIGGER {table}_append_only
        BEFORE UPDATE OR DELETE ON {table}
        FOR EACH ROW EXECUTE FUNCTION reject_audit_log_mutation();
    """)


def upgrade() -> None:
    op.create_table(
        "finance_stock_links",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("finance_transaction_id", pg.UUID(as_uuid=True), sa.ForeignKey("finance_transactions.id"), nullable=False),
        sa.Column("stock_movement_id", pg.UUID(as_uuid=True), sa.ForeignKey("stock_movements.id"), nullable=False),
        sa.Column("cost_estimated", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("finance_transaction_id", name="uq_stock_link_transaction"),
        sa.UniqueConstraint("stock_movement_id", name="uq_stock_link_movement"),   # one expense per movement
    )
    op.create_index("ix_finance_stock_links_organization_id", "finance_stock_links", ["organization_id"])
    _append_only("finance_stock_links")

    op.create_table(
        "stock_cost_reviews",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("stock_movement_id", pg.UUID(as_uuid=True), sa.ForeignKey("stock_movements.id"), nullable=False),
        sa.Column("old_unit_cost", sa.Numeric(12, 2), nullable=False),
        sa.Column("new_unit_cost", sa.Numeric(12, 2), nullable=False),
        sa.Column("adjustment_transaction_id", pg.UUID(as_uuid=True), sa.ForeignKey("finance_transactions.id"), nullable=True),
        sa.Column("reason", sa.String(255), nullable=True),
        sa.Column("reviewed_by", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("stock_movement_id", name="uq_stock_cost_review_movement"),   # reviewed once; later changes are new ledger rows
    )
    op.create_index("ix_stock_cost_reviews_organization_id", "stock_cost_reviews", ["organization_id"])
    _append_only("stock_cost_reviews")

    op.create_table(
        "finance_equity_entries",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("entry_type", sa.String(24), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("entry_date", sa.Date, nullable=False),
        sa.Column("note", sa.String(255), nullable=True),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("entry_type in ('opening_balance','capital_contribution','drawing')", name="valid_equity_entry_type"),
        sa.CheckConstraint("amount > 0", name="equity_entry_amount_positive"),
    )
    op.create_index("ix_finance_equity_entries_organization_id", "finance_equity_entries", ["organization_id"])
    op.create_index("ix_finance_equity_entries_entry_date", "finance_equity_entries", ["entry_date"])
    _append_only("finance_equity_entries")

    # Link history: pair each existing stock-usage expense with its movement (see module docstring).
    op.execute(BACKFILL_SQL)


def downgrade() -> None:
    # The links, reviews and equity entries are derived/auxiliary; the ledger rows they point at stay.
    for table in ("finance_equity_entries", "stock_cost_reviews", "finance_stock_links"):
        op.execute(f"DROP TRIGGER IF EXISTS {table}_append_only ON {table};")
        op.drop_table(table)
