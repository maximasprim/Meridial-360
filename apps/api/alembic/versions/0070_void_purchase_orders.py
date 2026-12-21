"""Let a purchase order that was never actioned be deleted (voided), without touching its audit trail.

Revision ID: 0070
Revises: 0069

A purchase order always has a status history, and that history is append-only at the database level (spec §28), so the order
itself can never be physically removed. Deleting one therefore marks it voided - the same `voided_at` / `voided_by` /
`void_reason` convention crop sales and costs already use - and every list and lookup leaves voided orders out.

Three nullable columns on purchase_orders; nothing existing is changed and no existing row is touched.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0070"
down_revision = "0069"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("purchase_orders", sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("purchase_orders", sa.Column("voided_by", pg.UUID(as_uuid=True), nullable=True))
    op.add_column("purchase_orders", sa.Column("void_reason", sa.String(255), nullable=True))


def downgrade() -> None:
    op.drop_column("purchase_orders", "void_reason")
    op.drop_column("purchase_orders", "voided_by")
    op.drop_column("purchase_orders", "voided_at")
