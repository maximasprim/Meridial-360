"""Allow the 'purchase_reversal' stock movement, written when a received purchase order is reversed.

Revision ID: 0071
Revises: 0070

Only widens the list of allowed movement types. No existing row or column is changed.
"""
from alembic import op

revision = "0071"
down_revision = "0070"
branch_labels = None
depends_on = None

_OLD = "'purchase','sale','consumption','transfer','adjustment','wastage','return','expired','opening_balance'"


def upgrade() -> None:
    op.drop_constraint("valid_movement_type", "stock_movements", type_="check")
    op.create_check_constraint("valid_movement_type", "stock_movements", f"movement_type in ({_OLD},'purchase_reversal')")


def downgrade() -> None:
    op.drop_constraint("valid_movement_type", "stock_movements", type_="check")
    # NOT VALID: reversals already written stay (the ledger is append-only); only new rows are checked
    op.execute(f"ALTER TABLE stock_movements ADD CONSTRAINT ck_stock_movements_valid_movement_type CHECK (movement_type in ({_OLD})) NOT VALID")
