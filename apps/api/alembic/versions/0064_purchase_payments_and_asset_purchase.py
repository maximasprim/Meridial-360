"""Purchase order payment details and Finance posting; recording an asset's purchase in Finance.

Revision ID: 0064
Revises: 0063

  * purchase_orders: paid_on, payment_method, payment_reference, finance_posted_at.
  * purchase_order_items: expense_category - the Finance category a non-stock line is booked under when the order is paid.
  * assets: purchase_recorded_at, purchase_recorded_amount - set once the purchase has been booked to Finance.
  * Two unique indexes on finance_transactions so that, whatever the application does, a purchase order's category and an
    asset's purchase can each be booked only once.
Existing orders and assets are untouched: orders already paid stay unposted until "Record in Finance" is pressed on them.
"""
import sqlalchemy as sa
from alembic import op

revision = "0064"
down_revision = "0063"
branch_labels = None
depends_on = None

EXPENSE_CATEGORIES = ("feed", "veterinary", "labour", "transport", "utilities", "maintenance", "equipment", "marketing",
                      "seed", "fertilizer", "chemicals", "fuel", "lease", "insurance", "other_expense")


def upgrade() -> None:
    op.add_column("purchase_orders", sa.Column("paid_on", sa.Date, nullable=True))
    op.add_column("purchase_orders", sa.Column("payment_method", sa.String(16), nullable=True))
    op.add_column("purchase_orders", sa.Column("payment_reference", sa.String(64), nullable=True))
    op.add_column("purchase_orders", sa.Column("finance_posted_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint("valid_po_payment_method", "purchase_orders",
                               "payment_method is null or payment_method in ('cash','bank','mobile_money','cheque')")
    op.add_column("purchase_order_items", sa.Column("expense_category", sa.String(32), nullable=True))
    cats = ",".join(f"'{c}'" for c in EXPENSE_CATEGORIES)
    op.create_check_constraint("valid_po_item_expense_category", "purchase_order_items", f"expense_category is null or expense_category in ({cats})")
    op.add_column("assets", sa.Column("purchase_recorded_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("assets", sa.Column("purchase_recorded_amount", sa.Numeric(12, 2), nullable=True))
    op.execute("CREATE UNIQUE INDEX uq_finance_purchase_order_category ON finance_transactions (reference_id, category) "
               "WHERE reference_type = 'purchase_order'")
    op.execute("CREATE UNIQUE INDEX uq_finance_asset_purchase ON finance_transactions (reference_id) "
               "WHERE reference_type = 'asset' AND transaction_type = 'expense'")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_finance_asset_purchase")
    op.execute("DROP INDEX IF EXISTS uq_finance_purchase_order_category")
    op.drop_column("assets", "purchase_recorded_amount")
    op.drop_column("assets", "purchase_recorded_at")
    op.drop_constraint("valid_po_item_expense_category", "purchase_order_items", type_="check")
    op.drop_column("purchase_order_items", "expense_category")
    op.drop_constraint("valid_po_payment_method", "purchase_orders", type_="check")
    for column in ("finance_posted_at", "payment_reference", "payment_method", "paid_on"):
        op.drop_column("purchase_orders", column)
