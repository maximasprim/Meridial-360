import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.advisor import chat, insights, nutrition, schemas, service, tools
from app.modules.advisor.models import AIRecommendation, FeedNutrient, RationProfile
from app.modules.advisor.providers import AIError, Turn, get_provider, provider_configured
from app.modules.identity.deps import require_permission
from app.modules.identity.models import User
from app.modules.identity.service import get_user_permissions

router = APIRouter(prefix="/api/v1/advisor", tags=["advisor"])


async def _ctx(db: AsyncSession, user: User) -> tools.Ctx:
    return tools.Ctx(db, user.organization_id, user.id, await get_user_permissions(db, user))


# ------------------------------------------------------------------------------------------ status and settings
@router.get("/status")
async def status(user: User = Depends(require_permission("advisor.view")), db: AsyncSession = Depends(get_db)):
    return await service.status_report(db, user.organization_id)


@router.put("/settings")
async def update_settings(req: schemas.SettingsIn, user: User = Depends(require_permission("advisor.manage")), db: AsyncSession = Depends(get_db)):
    """Switch the AI assistant on or off for this farm. While it is off nothing is ever sent to the AI provider."""
    await service.set_ai_enabled(db, user.organization_id, user.id, req.ai_enabled)
    return await service.status_report(db, user.organization_id)


@router.post("/test")
async def test_connection(user: User = Depends(require_permission("advisor.manage")), db: AsyncSession = Depends(get_db)):
    """Check the server's AI key and model with a trivial question. No farm data is sent."""
    if not provider_configured():
        raise HTTPException(503, "The AI assistant is not set up on this server (AI_PROVIDER and GEMINI_API_KEY).")
    provider = get_provider()
    try:
        res = await provider.generate("Reply with the single word OK.", [Turn("user", text="Connection test.")], max_output_tokens=20, temperature=0.0)
    except AIError as exc:
        raise HTTPException(502, exc.user_message)
    await service._meter(db, user.organization_id, res.tokens_in, res.tokens_out)
    return {"ok": True, "provider": provider.name, "model": provider.model, "reply": (res.text or "").strip()[:40]}


# ----------------------------------------------------------------------------------------------------- insights
@router.get("/insights")
async def list_insights(areas: str | None = Query(None, description="Comma-separated: weights,dairy,inventory,finance,receivables"),
                        user: User = Depends(require_permission("advisor.view")), db: AsyncSession = Depends(get_db)):
    """What needs attention, computed from the farm's records (no AI). Only the areas the user may see."""
    ctx = await _ctx(db, user)
    wanted = [a.strip() for a in areas.split(",") if a.strip()] if areas else None
    found = await insights.run_all(db, ctx.org_id, ctx.permissions, wanted)
    counts = {s: sum(1 for f in found if f["severity"] == s) for s in ("high", "medium", "low", "info")}
    return {"count": len(found), "by_severity": counts, "areas": [a for a, p in insights.AREA_PERMISSION.items() if p in ctx.permissions], "findings": found}


@router.post("/briefing")
async def make_briefing(req: schemas.BriefingIn, user: User = Depends(require_permission("advisor.view")), db: AsyncSession = Depends(get_db)):
    """Today's briefing: written by the AI when it is available, otherwise built from the findings alone."""
    return await service.briefing(db, await _ctx(db, user), req.use_ai)


@router.post("/explain")
async def explain_finding(req: schemas.ExplainIn, user: User = Depends(require_permission("advisor.run")), db: AsyncSession = Depends(get_db)):
    return await service.explain(db, await _ctx(db, user), req.finding_id)


@router.post("/ask")
async def ask_question(req: schemas.AskIn, user: User = Depends(require_permission("advisor.run")), db: AsyncSession = Depends(get_db)):
    return await service.ask(db, await _ctx(db, user), req.question, req.history)


# ---------------------------------------------------------------------------------------- the running chat (Ask tab, floating chat)
@router.get("/chat", response_model=schemas.ChatPageOut)
async def chat_history(limit: int = Query(30, ge=1, le=100), before: int | None = Query(None, ge=1, description="seq of the oldest message already loaded"),
                       user: User = Depends(require_permission("advisor.run")), db: AsyncSession = Depends(get_db)):
    """This person's own conversation with the advisor, newest page first-loaded, oldest-first within the page. Nobody else can read it."""
    return await chat.history(db, user.organization_id, user.id, limit, before)


@router.post("/chat", response_model=schemas.ChatSendOut)
async def chat_send(req: schemas.ChatSendIn, user: User = Depends(require_permission("advisor.run")), db: AsyncSession = Depends(get_db)):
    """Send a message: the advisor answers (seeing the recent conversation as its memory) and both are saved. Nothing is saved if it fails."""
    return await chat.send(db, await _ctx(db, user), req.text)


@router.delete("/chat", status_code=204)
async def chat_clear(user: User = Depends(require_permission("advisor.run")), db: AsyncSession = Depends(get_db)):
    """Clear this person's conversation. The advisor starts the next one with no memory of it."""
    await chat.clear(db, user.organization_id, user.id)
    return Response(status_code=204)


@router.post("/draft")
async def draft_message(req: schemas.DraftIn, user: User = Depends(require_permission("advisor.run")), db: AsyncSession = Depends(get_db)):
    """A drafted message to review and send yourself. Nothing is sent from here."""
    return await service.draft(db, await _ctx(db, user), req.kind, req.subject_id, req.tone)


# --------------------------------------------------------------------------------------------------- feed library
@router.get("/feeds", response_model=list[schemas.FeedOut])
async def list_feeds(user: User = Depends(require_permission("advisor.view")), db: AsyncSession = Depends(get_db)):
    q = select(FeedNutrient).where(FeedNutrient.organization_id == user.organization_id).order_by(FeedNutrient.name)
    return list((await db.execute(q)).scalars().all())


async def _check_item(db: AsyncSession, org_id: uuid.UUID, item_id: uuid.UUID | None) -> None:
    if item_id is None:
        return
    from app.modules.inventory.models import InventoryItem
    if (await db.execute(select(InventoryItem.id).where(InventoryItem.id == item_id, InventoryItem.organization_id == org_id))).first() is None:
        raise HTTPException(404, "Stock item not found")


@router.post("/feeds", response_model=schemas.FeedOut, status_code=201)
async def add_feed(req: schemas.FeedIn, user: User = Depends(require_permission("advisor.manage")), db: AsyncSession = Depends(get_db)):
    await _check_item(db, user.organization_id, req.inventory_item_id)
    feed = FeedNutrient(organization_id=user.organization_id, **req.model_dump())
    db.add(feed)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "A feed with that name already exists")
    await db.refresh(feed)
    return feed


@router.patch("/feeds/{feed_id}", response_model=schemas.FeedOut)
async def update_feed(feed_id: uuid.UUID, req: schemas.FeedPatch, user: User = Depends(require_permission("advisor.manage")), db: AsyncSession = Depends(get_db)):
    feed = (await db.execute(select(FeedNutrient).where(FeedNutrient.id == feed_id, FeedNutrient.organization_id == user.organization_id))).scalar_one_or_none()
    if feed is None:
        raise HTTPException(404, "Feed not found")
    changes = req.model_dump(exclude_unset=True)
    await _check_item(db, user.organization_id, changes.get("inventory_item_id"))
    for k, v in changes.items():
        setattr(feed, k, v)
    lo, hi = feed.min_inclusion_pct_dm, feed.max_inclusion_pct_dm
    if lo is not None and hi is not None and float(lo) > float(hi):
        raise HTTPException(422, "The minimum inclusion cannot be above the maximum")
    feed.updated_at = datetime.now(timezone.utc)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "A feed with that name already exists")
    await db.refresh(feed)
    return feed


@router.get("/feed-stock")
async def feed_stock(user: User = Depends(require_permission("advisor.view")), db: AsyncSession = Depends(get_db)):
    """Feeds in stock with recent use and days of cover."""
    if "inventory.read" not in await get_user_permissions(db, user):
        raise HTTPException(403, "Missing required permission: inventory.read")
    return await service.feed_stock_overview(db, user.organization_id)


# ------------------------------------------------------------------------------------------------ ration profiles
@router.get("/ration-profiles", response_model=list[schemas.ProfileOut])
async def list_profiles(user: User = Depends(require_permission("advisor.view")), db: AsyncSession = Depends(get_db)):
    q = select(RationProfile).where(RationProfile.organization_id == user.organization_id).order_by(RationProfile.name)
    return list((await db.execute(q)).scalars().all())


@router.post("/ration-profiles", response_model=schemas.ProfileOut, status_code=201)
async def add_profile(req: schemas.ProfileIn, user: User = Depends(require_permission("advisor.manage")), db: AsyncSession = Depends(get_db)):
    p = RationProfile(organization_id=user.organization_id, status="draft", **req.model_dump())
    db.add(p)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "A profile with that name already exists")
    await db.refresh(p)
    return p


@router.put("/ration-profiles/{profile_id}", response_model=schemas.ProfileOut)
async def replace_profile(profile_id: uuid.UUID, req: schemas.ProfileIn, user: User = Depends(require_permission("advisor.manage")), db: AsyncSession = Depends(get_db)):
    """Change a profile. Any change sends it back to DRAFT: the new requirements must be approved again before the optimiser uses them."""
    p = (await db.execute(select(RationProfile).where(RationProfile.id == profile_id, RationProfile.organization_id == user.organization_id))).scalar_one_or_none()
    if p is None:
        raise HTTPException(404, "Profile not found")
    for k, v in req.model_dump().items():
        setattr(p, k, v)
    p.status, p.approved_by, p.approved_at = "draft", None, None
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "A profile with that name already exists")
    await db.refresh(p)
    return p


@router.post("/ration-profiles/{profile_id}/approve", response_model=schemas.ProfileOut)
async def approve_profile(profile_id: uuid.UUID, user: User = Depends(require_permission("advisor.manage")), db: AsyncSession = Depends(get_db)):
    """Confirm these requirements are right for the animals (ideally checked with a nutritionist). Only approved profiles drive rations."""
    p = (await db.execute(select(RationProfile).where(RationProfile.id == profile_id, RationProfile.organization_id == user.organization_id))).scalar_one_or_none()
    if p is None:
        raise HTTPException(404, "Profile not found")
    p.status, p.approved_by, p.approved_at = "approved", user.id, datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(p)
    return p


@router.post("/templates")
async def load_starter_templates(user: User = Depends(require_permission("advisor.manage")), db: AsyncSession = Depends(get_db)):
    """Add typical starter feeds and profiles (unverified, and profiles as drafts). Safe to run twice."""
    return await service.load_templates(db, user.organization_id)


# --------------------------------------------------------------------------------------------------------- rations
@router.post("/rations/optimise")
async def optimise_ration(req: schemas.OptimiseIn, user: User = Depends(require_permission("advisor.view")), db: AsyncSession = Depends(get_db)):
    """The cheapest ration that meets an approved profile (plain maths, no AI), optionally with an AI explanation."""
    ctx = await _ctx(db, user)
    result = await service.optimise_for_org(db, ctx.org_id, ctx.user_id, req.profile_id, req.body_weight_kg, req.head, req.feed_ids, req.use_stock,
                                            allow_draft=req.allow_draft, save=req.save)
    if "error" in result:
        raise HTTPException(422, result["error"])
    if req.explain and result.get("status") == "optimal":
        if "advisor.run" not in ctx.permissions:
            result["ai_note"] = "Running the AI needs permission to run the advisor."
        else:
            narrative = await service.explain_ration(db, ctx, result)
            if narrative is None:
                result["ai_note"] = "The AI explanation is not available right now."
            else:
                narrative.pop("_tokens", None)
                result["ai_explanation"] = narrative
                if result.get("recommendation_id"):
                    rec = await db.get(AIRecommendation, uuid.UUID(result["recommendation_id"]))
                    if rec is not None:
                        rec.payload = {**rec.payload, "ai_explanation": narrative}
                        await db.commit()
    return result


@router.post("/rations/evaluate")
async def evaluate_ration(req: schemas.EvaluateIn, user: User = Depends(require_permission("advisor.view")), db: AsyncSession = Depends(get_db)):
    """Check a ration someone already feeds (as-fed kg per head per day) against a profile."""
    profile = await service.find_profile(db, user.organization_id, req.profile_id)
    if profile is None:
        raise HTTPException(404, "Profile not found")
    feeds = {f.id: f for f in await service.load_feeds(db, user.organization_id, [i.feed_id for i in req.items], False)}
    quantities = []
    for item in req.items:
        feed = feeds.get(str(item.feed_id))
        if feed is None:
            raise HTTPException(404, "A feed in the list was not found")
        quantities.append((feed, item.as_fed_kg))
    try:
        result = nutrition.evaluate(service.to_profile(profile), quantities, req.body_weight_kg)
    except nutrition.RationError as exc:
        raise HTTPException(422, str(exc))
    result["profile"], result["profile_status"] = profile.name, profile.status
    return result


# -------------------------------------------------------------------------------------------- recommendations
def _visible(user: User, perms: set[str]):
    return None if "advisor.manage" in perms else user.id


@router.get("/recommendations", response_model=list[schemas.RecommendationOut])
async def list_recommendations(kind: str | None = None, status: str | None = Query(None, pattern="^(proposed|accepted|dismissed)$"), limit: int = Query(50, ge=1, le=200),
                               user: User = Depends(require_permission("advisor.view")), db: AsyncSession = Depends(get_db)):
    """What the advisor has suggested. You see your own; a farm owner sees everyone's."""
    q = select(AIRecommendation).where(AIRecommendation.organization_id == user.organization_id)
    owner = _visible(user, await get_user_permissions(db, user))
    if owner is not None:
        q = q.where(AIRecommendation.created_by == owner)
    if kind:
        q = q.where(AIRecommendation.kind == kind)
    if status:
        q = q.where(AIRecommendation.status == status)
    return list((await db.execute(q.order_by(AIRecommendation.created_at.desc()).limit(limit))).scalars().all())


@router.post("/recommendations/{rec_id}/review", response_model=schemas.RecommendationOut)
async def review_recommendation(rec_id: uuid.UUID, req: schemas.ReviewIn, user: User = Depends(require_permission("advisor.run")), db: AsyncSession = Depends(get_db)):
    """Accept or dismiss a suggestion, and say how useful it was. This only records your decision; it changes nothing else."""
    q = select(AIRecommendation).where(AIRecommendation.id == rec_id, AIRecommendation.organization_id == user.organization_id)
    owner = _visible(user, await get_user_permissions(db, user))
    if owner is not None:
        q = q.where(AIRecommendation.created_by == owner)
    rec = (await db.execute(q)).scalar_one_or_none()
    if rec is None:
        raise HTTPException(404, "Suggestion not found")
    rec.status, rec.rating, rec.review_note = req.status, req.rating, req.note
    rec.reviewed_by, rec.reviewed_at = user.id, datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(rec)
    return rec
