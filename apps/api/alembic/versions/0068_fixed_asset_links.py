"""Fixed assets in the formal books: link an existing expense to the asset it paid for.

Revision ID: 0068
Revises: 0067

An asset's purchase is an investment, not an expense. When the purchase was recorded from the asset itself (its "record
purchase" action) the link is already there (the ledger row points at the asset). Assets bought on a purchase order, or
whose cost was entered as an Equipment expense by hand, have no such link, so this table lets a person say "KES X of that
expense paid for this asset". The formal books then treat that part as an investment (a fixed asset that depreciates)
instead of an expense.

One new table, nothing existing is changed. Append-only, like the ledgers it points at (same trigger function, which also
lets an organisation purge delete it). A correction is a newer row for the same expense and asset: the LATEST row wins,
and an amount of 0 undoes the link.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0068"
down_revision = "0067"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "finance_asset_links",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("finance_transaction_id", pg.UUID(as_uuid=True), sa.ForeignKey("finance_transactions.id"), nullable=False),
        sa.Column("asset_id", pg.UUID(as_uuid=True), sa.ForeignKey("assets.id"), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("amount >= 0", name="asset_link_amount_not_negative"),
    )
    op.create_index("ix_finance_asset_links_organization_id", "finance_asset_links", ["organization_id"])
    op.create_index("ix_finance_asset_links_finance_transaction_id", "finance_asset_links", ["finance_transaction_id"])
    op.create_index("ix_finance_asset_links_asset_id", "finance_asset_links", ["asset_id"])
    op.execute("""
        CREATE TRIGGER finance_asset_links_append_only
        BEFORE UPDATE OR DELETE ON finance_asset_links
        FOR EACH ROW EXECUTE FUNCTION reject_audit_log_mutation();
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS finance_asset_links_append_only ON finance_asset_links;")
    op.drop_table("finance_asset_links")
