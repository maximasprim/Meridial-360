"""Advisor: AI-assisted insights, ration suggestions and plans.

Nothing here changes any farm record. Insights are computed from existing data; AI output and ration runs are stored as
RECOMMENDATIONS that a person accepts or dismisses, so there is a record of what was suggested, from what data, and what
was done about it.
"""
import uuid
from datetime import date, datetime, timezone

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Identity, Index, Integer, Numeric, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, UUIDPKMixin


def _now() -> datetime:
    return datetime.now(timezone.utc)


class AIOrgSettings(Base, UUIDPKMixin):
    """Whether an organisation has agreed to let the AI assistant read its farm data. Off until an owner switches it on:
    only then is anything sent to the AI provider. Rule-based insights and the ration optimiser never need it."""
    __tablename__ = "ai_org_settings"
    __table_args__ = (UniqueConstraint("organization_id", name="uq_ai_org_settings_org"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    ai_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    consented_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    consented_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AIUsage(Base, UUIDPKMixin):
    """What the AI provider was used for, per organisation per day, so usage can be capped."""
    __tablename__ = "ai_usage"
    __table_args__ = (UniqueConstraint("organization_id", "day", name="uq_ai_usage_org_day"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    requests: Mapped[int] = mapped_column(Integer, default=0)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)


class AIRecommendation(Base, UUIDPKMixin):
    """Something the advisor suggested (an AI briefing or explanation, a drafted message, a ration), with the facts it was
    based on. A person reviews it: accepted or dismissed, optionally rated."""
    __tablename__ = "ai_recommendations"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    kind: Mapped[str] = mapped_column(String(24), index=True)             # briefing | explain | ask | draft | ration
    source: Mapped[str] = mapped_column(String(8))                         # ai | rules
    title: Mapped[str] = mapped_column(String(255))
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)             # the full structured result
    inputs: Mapped[dict] = mapped_column(JSONB, default=dict)              # the facts it was based on
    subject_type: Mapped[str | None] = mapped_column(String(24), nullable=True)
    subject_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(12), default="proposed", index=True)   # proposed | accepted | dismissed
    rating: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)          # 1 (not useful) .. 5 (very useful)
    review_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AIChatMessage(Base, UUIDPKMixin):
    """One message in a person's own, private conversation with the advisor (the chat on the Ask tab and the floating chat).

    Every user has one running thread, like a chat with a contact. The newest messages are what the advisor is shown as its memory of
    the conversation. Messages are saved in pairs - a question and its answer - and only once the answer exists, so a failed
    attempt leaves nothing behind. `seq` is a database identity, giving a strict order and a stable cursor for paging back.
    The answer is also logged in `ai_recommendations` (the History tab) exactly as an answer from /ask always was."""
    __tablename__ = "ai_chat_messages"
    __table_args__ = (Index("ix_ai_chat_messages_thread", "organization_id", "user_id", "seq"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(BigInteger, Identity(), index=True)
    role: Mapped[str] = mapped_column(String(9))                           # user | assistant
    content: Mapped[str] = mapped_column(Text)
    tools_used: Mapped[list] = mapped_column(JSONB, default=list)          # which records the answer looked at (assistant messages)
    recommendation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


FEED_KINDS = ("forage", "concentrate", "by_product", "mineral", "other")


class FeedNutrient(Base, UUIDPKMixin):
    """A feed and what is in it. Nutrient values are per kg of DRY MATTER (dm_pct says how much of the as-fed weight that is).
    `verified` says the values came from a lab test or a nutritionist; anything else is a typical value and results that use
    it are marked low-confidence. The price is the as-fed price per kg, entered here or taken from the linked stock item."""
    __tablename__ = "feed_nutrients"
    __table_args__ = (UniqueConstraint("organization_id", "name", name="uq_feed_nutrients_org_name"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(16))
    inventory_item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("inventory_items.id"), nullable=True)
    dm_pct: Mapped[float] = mapped_column(Numeric(5, 2))
    cp_pct_dm: Mapped[float] = mapped_column(Numeric(5, 2))
    me_mj_per_kg_dm: Mapped[float] = mapped_column(Numeric(5, 2))
    ndf_pct_dm: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    ca_pct_dm: Mapped[float | None] = mapped_column(Numeric(6, 3), nullable=True)
    p_pct_dm: Mapped[float | None] = mapped_column(Numeric(6, 3), nullable=True)
    price_per_kg: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True)
    max_inclusion_pct_dm: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    min_inclusion_pct_dm: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    source: Mapped[str | None] = mapped_column(String(255), nullable=True)
    verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RationProfile(Base, UUIDPKMixin):
    """What a group of animals needs, set by the farm (ideally with a nutritionist). The optimiser only runs on an APPROVED
    profile. Requirements are per kg of dry matter unless stated."""
    __tablename__ = "ration_profiles"
    __table_args__ = (UniqueConstraint("organization_id", "name", name="uq_ration_profiles_org_name"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    name: Mapped[str] = mapped_column(String(120))
    species: Mapped[str] = mapped_column(String(24))
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    body_weight_min_kg: Mapped[float | None] = mapped_column(Numeric(7, 2), nullable=True)
    body_weight_max_kg: Mapped[float | None] = mapped_column(Numeric(7, 2), nullable=True)
    target_adg_kg: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)      # growth this ration is meant for
    target_milk_l: Mapped[float | None] = mapped_column(Numeric(6, 2), nullable=True)      # or milk per day
    dmi_pct_bw: Mapped[float] = mapped_column(Numeric(4, 2))                                # dry matter intake, % of body weight
    me_mj_per_kg_dm_min: Mapped[float] = mapped_column(Numeric(5, 2))
    cp_pct_dm_min: Mapped[float] = mapped_column(Numeric(5, 2))
    ndf_pct_dm_min: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    ca_pct_dm_min: Mapped[float | None] = mapped_column(Numeric(6, 3), nullable=True)
    p_pct_dm_min: Mapped[float | None] = mapped_column(Numeric(6, 3), nullable=True)
    ca_p_ratio_min: Mapped[float | None] = mapped_column(Numeric(4, 2), nullable=True)
    ca_p_ratio_max: Mapped[float | None] = mapped_column(Numeric(4, 2), nullable=True)
    min_forage_pct_dm: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    max_concentrate_pct_dm: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="draft", server_default="draft")   # draft | approved
    is_template: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    approved_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
