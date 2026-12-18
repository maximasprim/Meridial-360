"""Advisor: AI-assisted insights, ration suggestions and plans.

Revision ID: 0069
Revises: 0068

Five new tables and three new permissions; nothing existing is changed. The AI is OFF for every organisation until an owner
switches it on (ai_org_settings), and the provider itself is off until configured in the environment, so this adds no
behaviour until someone chooses it.

  ai_org_settings     consent: an owner must switch the AI assistant on before any farm data goes to the AI provider
  ai_usage            requests and tokens per organisation per day (so use can be capped)
  ai_recommendations  what the advisor suggested, what it was based on, and what a person did with it
  feed_nutrients      the feed library (nutrient content and price per feed)
  ration_profiles     what a group of animals needs; the optimiser only runs on an approved profile

Permissions: advisor.view (Farm Owner, Farm Manager, Livestock Manager, Crop Manager, Veterinarian, Accountant, Inventory
Manager), advisor.run (Farm Owner, Farm Manager, Livestock Manager: running the AI uses the organisation's allowance),
advisor.manage (Farm Owner: feed library, profiles, the AI switch). An explicit list, so no narrow role gets it by accident.
"""
import uuid

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import postgresql as pg

revision = "0069"
down_revision = "0068"
branch_labels = None
depends_on = None

PERMISSIONS = [
    ("advisor.view", "See the Advisor: insights, suggestions and ration results"),
    ("advisor.run", "Run the AI assistant and the ration optimiser (uses the organisation's AI allowance)"),
    ("advisor.manage", "Manage the feed library and ration profiles, approve profiles, and switch the AI assistant on or off"),
]


def _permission_id(bind, code: str, description: str):
    row = bind.execute(text("SELECT id FROM permissions WHERE code = :c"), {"c": code}).fetchone()
    if row:
        return row[0]
    pid = uuid.uuid4()
    bind.execute(text("INSERT INTO permissions (id, code, description) VALUES (:i, :c, :d)"), {"i": pid, "c": code, "d": description})
    return pid


def _grant(bind) -> None:
    """Create the permissions and give them to the roles that already exist (new organisations get them from the code)."""
    ids = {code: _permission_id(bind, code, desc) for code, desc in PERMISSIONS}
    grant = ("INSERT INTO role_permissions (role_id, permission_id) SELECT {sel} FROM {frm} "
             "ON CONFLICT (role_id, permission_id) DO NOTHING")
    for code in ids:                                                   # the Farm Owner holds every permission
        bind.execute(text(grant.format(sel="r.id, CAST(:p AS uuid)", frm="roles r WHERE r.is_system AND r.name = 'Farm Owner'")), {"p": ids[code]})
    for role in ("Farm Manager", "Livestock Manager"):                 # they can run it too
        bind.execute(text(grant.format(sel="r.id, CAST(:p AS uuid)", frm="roles r WHERE r.is_system AND r.name = :n")), {"p": ids["advisor.run"], "n": role})
    for role in ("Farm Manager", "Livestock Manager", "Crop Manager", "Veterinarian", "Accountant", "Inventory Manager"):     # who can see it
        bind.execute(text(grant.format(sel="r.id, CAST(:p AS uuid)", frm="roles r WHERE r.is_system AND r.name = :n")), {"p": ids["advisor.view"], "n": role})


def upgrade() -> None:
    uid = lambda: pg.UUID(as_uuid=True)
    op.create_table(
        "ai_org_settings",
        sa.Column("id", uid(), primary_key=True),
        sa.Column("organization_id", uid(), nullable=False),
        sa.Column("ai_enabled", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("consented_by", uid(), nullable=True),
        sa.Column("consented_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("organization_id", name="uq_ai_org_settings_org"),
    )
    op.create_index("ix_ai_org_settings_organization_id", "ai_org_settings", ["organization_id"])

    op.create_table(
        "ai_usage",
        sa.Column("id", uid(), primary_key=True),
        sa.Column("organization_id", uid(), nullable=False),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("requests", sa.Integer, nullable=False, server_default="0"),
        sa.Column("tokens_in", sa.Integer, nullable=False, server_default="0"),
        sa.Column("tokens_out", sa.Integer, nullable=False, server_default="0"),
        sa.UniqueConstraint("organization_id", "day", name="uq_ai_usage_org_day"),
    )
    op.create_index("ix_ai_usage_organization_id", "ai_usage", ["organization_id"])
    op.create_index("ix_ai_usage_day", "ai_usage", ["day"])

    op.create_table(
        "ai_recommendations",
        sa.Column("id", uid(), primary_key=True),
        sa.Column("organization_id", uid(), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("source", sa.String(8), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("summary", sa.Text, nullable=True),
        sa.Column("payload", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("inputs", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("subject_type", sa.String(24), nullable=True),
        sa.Column("subject_id", sa.String(64), nullable=True),
        sa.Column("model", sa.String(64), nullable=True),
        sa.Column("tokens_in", sa.Integer, nullable=False, server_default="0"),
        sa.Column("tokens_out", sa.Integer, nullable=False, server_default="0"),
        sa.Column("status", sa.String(12), nullable=False, server_default="proposed"),
        sa.Column("rating", sa.SmallInteger, nullable=True),
        sa.Column("review_note", sa.String(500), nullable=True),
        sa.Column("created_by", uid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("reviewed_by", uid(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status in ('proposed','accepted','dismissed')", name="valid_ai_recommendation_status"),
        sa.CheckConstraint("rating is null or (rating >= 1 and rating <= 5)", name="valid_ai_recommendation_rating"),
        sa.CheckConstraint("source in ('ai','rules')", name="valid_ai_recommendation_source"),
    )
    for col in ("organization_id", "kind", "status", "created_at"):
        op.create_index(f"ix_ai_recommendations_{col}", "ai_recommendations", [col])

    op.create_table(
        "feed_nutrients",
        sa.Column("id", uid(), primary_key=True),
        sa.Column("organization_id", uid(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("inventory_item_id", uid(), sa.ForeignKey("inventory_items.id"), nullable=True),
        sa.Column("dm_pct", sa.Numeric(5, 2), nullable=False),
        sa.Column("cp_pct_dm", sa.Numeric(5, 2), nullable=False),
        sa.Column("me_mj_per_kg_dm", sa.Numeric(5, 2), nullable=False),
        sa.Column("ndf_pct_dm", sa.Numeric(5, 2), nullable=True),
        sa.Column("ca_pct_dm", sa.Numeric(6, 3), nullable=True),
        sa.Column("p_pct_dm", sa.Numeric(6, 3), nullable=True),
        sa.Column("price_per_kg", sa.Numeric(10, 2), nullable=True),
        sa.Column("max_inclusion_pct_dm", sa.Numeric(5, 2), nullable=True),
        sa.Column("min_inclusion_pct_dm", sa.Numeric(5, 2), nullable=True),
        sa.Column("source", sa.String(255), nullable=True),
        sa.Column("verified", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("organization_id", "name", name="uq_feed_nutrients_org_name"),
        sa.CheckConstraint("kind in ('forage','concentrate','by_product','mineral','other')", name="valid_feed_kind"),
        sa.CheckConstraint("dm_pct > 0 and dm_pct <= 100", name="valid_feed_dm"),
        sa.CheckConstraint("cp_pct_dm >= 0 and cp_pct_dm <= 100", name="valid_feed_cp"),
        sa.CheckConstraint("me_mj_per_kg_dm >= 0 and me_mj_per_kg_dm <= 20", name="valid_feed_me"),
    )
    op.create_index("ix_feed_nutrients_organization_id", "feed_nutrients", ["organization_id"])

    op.create_table(
        "ration_profiles",
        sa.Column("id", uid(), primary_key=True),
        sa.Column("organization_id", uid(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("species", sa.String(24), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("body_weight_min_kg", sa.Numeric(7, 2), nullable=True),
        sa.Column("body_weight_max_kg", sa.Numeric(7, 2), nullable=True),
        sa.Column("target_adg_kg", sa.Numeric(5, 2), nullable=True),
        sa.Column("target_milk_l", sa.Numeric(6, 2), nullable=True),
        sa.Column("dmi_pct_bw", sa.Numeric(4, 2), nullable=False),
        sa.Column("me_mj_per_kg_dm_min", sa.Numeric(5, 2), nullable=False),
        sa.Column("cp_pct_dm_min", sa.Numeric(5, 2), nullable=False),
        sa.Column("ndf_pct_dm_min", sa.Numeric(5, 2), nullable=True),
        sa.Column("ca_pct_dm_min", sa.Numeric(6, 3), nullable=True),
        sa.Column("p_pct_dm_min", sa.Numeric(6, 3), nullable=True),
        sa.Column("ca_p_ratio_min", sa.Numeric(4, 2), nullable=True),
        sa.Column("ca_p_ratio_max", sa.Numeric(4, 2), nullable=True),
        sa.Column("min_forage_pct_dm", sa.Numeric(5, 2), nullable=True),
        sa.Column("max_concentrate_pct_dm", sa.Numeric(5, 2), nullable=True),
        sa.Column("status", sa.String(10), nullable=False, server_default="draft"),
        sa.Column("is_template", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("approved_by", uid(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("organization_id", "name", name="uq_ration_profiles_org_name"),
        sa.CheckConstraint("status in ('draft','approved')", name="valid_ration_profile_status"),
        sa.CheckConstraint("dmi_pct_bw >= 0.5 and dmi_pct_bw <= 6", name="valid_ration_dmi"),
    )
    op.create_index("ix_ration_profiles_organization_id", "ration_profiles", ["organization_id"])

    _grant(op.get_bind())


def downgrade() -> None:
    bind = op.get_bind()
    for code, _ in PERMISSIONS:
        bind.execute(text("DELETE FROM role_permissions WHERE permission_id IN (SELECT id FROM permissions WHERE code = :c)"), {"c": code})
        bind.execute(text("DELETE FROM permissions WHERE code = :c"), {"c": code})
    for table in ("ration_profiles", "feed_nutrients", "ai_recommendations", "ai_usage", "ai_org_settings"):
        op.drop_table(table)
