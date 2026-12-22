import uuid
from datetime import datetime
from typing import Any

from pydantic import field_validator, BaseModel, ConfigDict, Field, model_validator

KIND_PATTERN = "^(forage|concentrate|by_product|mineral|other)$"


class FeedIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: str = Field(pattern=KIND_PATTERN)
    dm_pct: float = Field(gt=0, le=100)
    cp_pct_dm: float = Field(ge=0, le=100)
    me_mj_per_kg_dm: float = Field(ge=0, le=20)
    ndf_pct_dm: float | None = Field(default=None, ge=0, le=100)
    ca_pct_dm: float | None = Field(default=None, ge=0, le=40)
    p_pct_dm: float | None = Field(default=None, ge=0, le=25)
    price_per_kg: float | None = Field(default=None, ge=0)
    max_inclusion_pct_dm: float | None = Field(default=None, ge=0, le=100)
    min_inclusion_pct_dm: float | None = Field(default=None, ge=0, le=100)
    inventory_item_id: uuid.UUID | None = None
    source: str | None = Field(default=None, max_length=255)
    verified: bool = False
    is_active: bool = True

    @model_validator(mode="after")
    def _limits(self):
        if self.min_inclusion_pct_dm is not None and self.max_inclusion_pct_dm is not None and self.min_inclusion_pct_dm > self.max_inclusion_pct_dm:
            raise ValueError("The minimum inclusion cannot be above the maximum")
        return self


class FeedPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    kind: str | None = Field(default=None, pattern=KIND_PATTERN)
    dm_pct: float | None = Field(default=None, gt=0, le=100)
    cp_pct_dm: float | None = Field(default=None, ge=0, le=100)
    me_mj_per_kg_dm: float | None = Field(default=None, ge=0, le=20)
    ndf_pct_dm: float | None = Field(default=None, ge=0, le=100)
    ca_pct_dm: float | None = Field(default=None, ge=0, le=40)
    p_pct_dm: float | None = Field(default=None, ge=0, le=25)
    price_per_kg: float | None = Field(default=None, ge=0)
    max_inclusion_pct_dm: float | None = Field(default=None, ge=0, le=100)
    min_inclusion_pct_dm: float | None = Field(default=None, ge=0, le=100)
    inventory_item_id: uuid.UUID | None = None
    source: str | None = Field(default=None, max_length=255)
    verified: bool | None = None
    is_active: bool | None = None


class FeedOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    kind: str
    dm_pct: float
    cp_pct_dm: float
    me_mj_per_kg_dm: float
    ndf_pct_dm: float | None
    ca_pct_dm: float | None
    p_pct_dm: float | None
    price_per_kg: float | None
    max_inclusion_pct_dm: float | None
    min_inclusion_pct_dm: float | None
    inventory_item_id: uuid.UUID | None
    source: str | None
    verified: bool
    is_active: bool


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    species: str = Field(min_length=1, max_length=24)
    description: str | None = Field(default=None, max_length=500)
    body_weight_min_kg: float | None = Field(default=None, ge=20, le=1200)
    body_weight_max_kg: float | None = Field(default=None, ge=20, le=1200)
    target_adg_kg: float | None = Field(default=None, ge=0, le=3)
    target_milk_l: float | None = Field(default=None, ge=0, le=80)
    dmi_pct_bw: float = Field(ge=0.5, le=6)
    me_mj_per_kg_dm_min: float = Field(ge=4, le=16)
    cp_pct_dm_min: float = Field(ge=3, le=40)
    ndf_pct_dm_min: float | None = Field(default=None, ge=0, le=80)
    ca_pct_dm_min: float | None = Field(default=None, ge=0, le=5)
    p_pct_dm_min: float | None = Field(default=None, ge=0, le=3)
    ca_p_ratio_min: float | None = Field(default=None, ge=0.5, le=5)
    ca_p_ratio_max: float | None = Field(default=None, ge=0.5, le=8)
    min_forage_pct_dm: float | None = Field(default=None, ge=0, le=100)
    max_concentrate_pct_dm: float | None = Field(default=None, ge=0, le=100)

    @model_validator(mode="after")
    def _ranges(self):
        if self.body_weight_min_kg and self.body_weight_max_kg and self.body_weight_min_kg > self.body_weight_max_kg:
            raise ValueError("The minimum body weight cannot be above the maximum")
        if self.ca_p_ratio_min and self.ca_p_ratio_max and self.ca_p_ratio_min > self.ca_p_ratio_max:
            raise ValueError("The Ca:P minimum cannot be above the maximum")
        if self.min_forage_pct_dm is not None and self.max_concentrate_pct_dm is not None and self.min_forage_pct_dm + self.max_concentrate_pct_dm < 100 - 3:
            raise ValueError("Minimum forage plus maximum concentrate leaves no room for a complete ration")
        return self


class ProfileOut(ProfileIn):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    status: str
    is_template: bool
    approved_at: datetime | None = None


class OptimiseIn(BaseModel):
    profile_id: uuid.UUID
    body_weight_kg: float = Field(ge=20, le=1200)
    head: int = Field(default=1, ge=1, le=5000)
    feed_ids: list[uuid.UUID] | None = None
    use_stock: bool = True
    save: bool = True
    explain: bool = False
    allow_draft: bool = False


class EvaluateItem(BaseModel):
    feed_id: uuid.UUID
    as_fed_kg: float = Field(ge=0, le=200)


class EvaluateIn(BaseModel):
    profile_id: uuid.UUID
    body_weight_kg: float = Field(ge=20, le=1200)
    items: list[EvaluateItem] = Field(min_length=1, max_length=30)


class SettingsIn(BaseModel):
    ai_enabled: bool


class AskTurn(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    text: str = Field(max_length=4000)


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    history: list[AskTurn] = Field(default_factory=list, max_length=10)


class ExplainIn(BaseModel):
    finding_id: str = Field(min_length=4, max_length=40)


class DraftIn(BaseModel):
    kind: str = Field(pattern="^receivable_reminder$")
    subject_id: str = Field(min_length=1, max_length=64)
    tone: str = Field(default="friendly", pattern="^(friendly|firm|formal)$")


class BriefingIn(BaseModel):
    use_ai: bool = True


class ReviewIn(BaseModel):
    status: str = Field(pattern="^(accepted|dismissed)$")
    rating: int | None = Field(default=None, ge=1, le=5)
    note: str | None = Field(default=None, max_length=500)


class RecommendationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    source: str
    title: str
    summary: str | None
    payload: dict[str, Any]
    subject_type: str | None
    subject_id: str | None
    model: str | None
    status: str
    rating: int | None
    review_note: str | None
    created_at: datetime
    reviewed_at: datetime | None


# ---- what the AI must answer with (also sent to the provider as the response schema)
class BriefingPriority(BaseModel):
    title: str
    why: str
    action: str
    finding_ids: list[str] = Field(default_factory=list)


class BriefingOut(BaseModel):
    headline: str
    priorities: list[BriefingPriority]
    watch: list[str] = Field(default_factory=list)
    good_news: list[str] = Field(default_factory=list)


class Cause(BaseModel):
    cause: str
    evidence: str
    confidence: str = Field(pattern="^(high|medium|low)$")


class ActionItem(BaseModel):
    action: str
    why: str
    when: str


class ExplainOut(BaseModel):
    summary: str
    likely_causes: list[Cause]
    actions: list[ActionItem]
    vet_needed: bool = False
    missing_data: list[str] = Field(default_factory=list)


class DraftOut(BaseModel):
    subject: str | None = None
    body: str


class RationNarrative(BaseModel):
    summary: str
    why_this_mix: str
    feeding_tips: list[str] = Field(default_factory=list)
    watch_outs: list[str] = Field(default_factory=list)
    questions_for_nutritionist: list[str] = Field(default_factory=list)


# ------------------------------------------------------------------------------------------------------ the running chat
class ChatSendIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)

    @field_validator("text")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Type a question first")
        return v


class ChatMessageOut(BaseModel):
    id: uuid.UUID
    seq: int
    role: str
    text: str
    tools_used: list[str] = Field(default_factory=list)
    created_at: datetime


class ChatPageOut(BaseModel):
    messages: list[ChatMessageOut]            # oldest first
    has_more: bool                            # there are earlier messages: ask again with before=<the first seq>


class ChatSendOut(BaseModel):
    user: ChatMessageOut
    assistant: ChatMessageOut
