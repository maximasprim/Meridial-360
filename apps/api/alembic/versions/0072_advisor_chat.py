"""A running chat with the advisor for each person (the Ask tab and the floating chat), with the conversation kept as the advisor's memory.

Revision ID: 0072
Revises: 0071

One new table, ai_chat_messages. Nothing existing is changed: /advisor/ask and the History tab work exactly as before, and an
answer given in the chat is still logged to ai_recommendations like any other.

  * Private: every row belongs to one user (and is removed with them, and with their organisation).
  * Ordered by `seq`, a database identity column, so the order is exact and "load earlier messages" has a stable cursor.
  * No new permission: the chat is for people who already hold advisor.run (it uses the farm's AI allowance).
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0072"
down_revision = "0071"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_chat_messages",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", pg.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("role", sa.String(9), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("tools_used", pg.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("recommendation_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("role in ('user','assistant')", name="ck_ai_chat_messages_role"),
    )
    op.create_index("ix_ai_chat_messages_organization_id", "ai_chat_messages", ["organization_id"])
    op.create_index("ix_ai_chat_messages_user_id", "ai_chat_messages", ["user_id"])
    op.create_index("ix_ai_chat_messages_seq", "ai_chat_messages", ["seq"])
    op.create_index("ix_ai_chat_messages_thread", "ai_chat_messages", ["organization_id", "user_id", "seq"])


def downgrade() -> None:
    op.drop_table("ai_chat_messages")
