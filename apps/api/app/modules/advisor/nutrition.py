"""Least-cost ration formulation. Plain maths, no AI: the AI only ever explains what this computes.

Given a requirement profile (what a group of animals needs), a set of feeds (what is in them, what they cost and how much is
in stock) and a body weight, find the cheapest mix of feeds, in kg per head per day, that meets every requirement. It is a
linear programme (solved with SciPy's HiGHS), so the answer is the true optimum, and when no mix can meet the requirements
it says which requirements are the problem and the best the available feeds can do.

Conventions: nutrient contents are per kg of DRY MATTER (DM); `dm_pct` converts between dry matter and as-fed weight; prices
are per kg AS-FED. The variables are kg of DM per head per day.

Safety rules that hold whatever the profile says (they exist so a typo can never produce a harmful ration):
  * total dry matter is fixed to the profile's intake for the animal's weight;
  * mineral supplements are capped at 3% of the dry matter, and a feed with no maximum gets a default cap for its kind;
  * a nutrient a feed has no value for counts as ZERO (this can only under-claim what the ration supplies, never over-claim);
  * a Ca:P ratio limit is only checked when every feed in play has both values, otherwise it is skipped and says so;
  * an unpriced feed is left out rather than treated as free.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

BW_MIN_KG, BW_MAX_KG = 20.0, 1200.0
MINERAL_CAP_PCT = 3.0
DEFAULT_MAX_INCLUSION = {"forage": 100.0, "concentrate": 70.0, "by_product": 40.0, "mineral": 2.0, "other": 20.0}
TOL = 1e-6


@dataclass
class Feed:
    id: str
    name: str
    kind: str                                   # forage | concentrate | by_product | mineral | other
    dm_pct: float
    cp_pct_dm: float
    me_mj_per_kg_dm: float
    ndf_pct_dm: float | None = None
    ca_pct_dm: float | None = None
    p_pct_dm: float | None = None
    price_per_kg: float | None = None           # as fed
    max_inclusion_pct_dm: float | None = None
    min_inclusion_pct_dm: float | None = None
    verified: bool = False
    available_kg: float | None = None           # as-fed kg available per day for the whole group (None = no limit)


@dataclass
class Profile:
    name: str
    dmi_pct_bw: float
    me_mj_per_kg_dm_min: float
    cp_pct_dm_min: float
    ndf_pct_dm_min: float | None = None
    ca_pct_dm_min: float | None = None
    p_pct_dm_min: float | None = None
    ca_p_ratio_min: float | None = None
    ca_p_ratio_max: float | None = None
    min_forage_pct_dm: float | None = None
    max_concentrate_pct_dm: float | None = None
    target_adg_kg: float | None = None
    target_milk_l: float | None = None


class RationError(ValueError):
    """The request cannot be worked on (bad weight, no usable feeds, ...)."""


def dmi_kg(profile: Profile, body_weight_kg: float) -> float:
    if not (BW_MIN_KG <= body_weight_kg <= BW_MAX_KG):
        raise RationError(f"Body weight must be between {BW_MIN_KG:g} and {BW_MAX_KG:g} kg.")
    return profile.dmi_pct_bw / 100.0 * body_weight_kg


def _v(x: float | None) -> float:
    return 0.0 if x is None else float(x)


def as_fed_kg(feed: Feed, dm_kg: float) -> float:
    return dm_kg / (feed.dm_pct / 100.0)


# ------------------------------------------------------------------------------------------------------ evaluate
def evaluate(profile: Profile, quantities: list[tuple[Feed, float]], body_weight_kg: float) -> dict[str, Any]:
    """What a given ration (feed, as-fed kg per head per day) supplies, and whether it meets the profile."""
    target = dmi_kg(profile, body_weight_kg)
    rows, dm_total = [], 0.0
    me = cp = ndf = ca = p = forage = conc = cost = 0.0
    for feed, kg_fed in quantities:
        dm = kg_fed * feed.dm_pct / 100.0
        dm_total += dm
        me += dm * feed.me_mj_per_kg_dm
        cp += dm * feed.cp_pct_dm / 100.0
        ndf += dm * _v(feed.ndf_pct_dm) / 100.0
        ca += dm * _v(feed.ca_pct_dm) / 100.0
        p += dm * _v(feed.p_pct_dm) / 100.0
        forage += dm if feed.kind == "forage" else 0.0
        conc += dm if feed.kind in ("concentrate", "by_product") else 0.0
        cost += kg_fed * _v(feed.price_per_kg)
        rows.append({"feed_id": feed.id, "name": feed.name, "kind": feed.kind, "as_fed_kg": round(kg_fed, 3), "dm_kg": round(dm, 3)})
    pct = lambda x: (x / dm_total * 100.0) if dm_total > 0 else 0.0
    achieved = {"dmi_kg": dm_total, "me_mj_per_kg_dm": me / dm_total if dm_total else 0.0, "cp_pct_dm": pct(cp), "ndf_pct_dm": pct(ndf),
                "ca_pct_dm": pct(ca), "p_pct_dm": pct(p), "ca_p_ratio": (ca / p) if p > 0 else None,
                "forage_pct_dm": pct(forage), "concentrate_pct_dm": pct(conc)}
    checks = []

    def check(key, label, required, got, kind="min", unit=""):
        if required is None:
            return
        met = (got is not None) and (got >= required - 0.005 if kind == "min" else got <= required + 0.005)
        checks.append({"key": key, "label": label, "required": round(float(required), 3), "achieved": None if got is None else round(got, 3),
                       "kind": kind, "unit": unit, "met": bool(met)})

    check("dmi", "Dry matter intake", target, dm_total, "min", "kg/day")
    check("me", "Energy (ME)", profile.me_mj_per_kg_dm_min, achieved["me_mj_per_kg_dm"], "min", "MJ/kg DM")
    check("cp", "Crude protein", profile.cp_pct_dm_min, achieved["cp_pct_dm"], "min", "% of DM")
    check("ndf", "Fibre (NDF)", profile.ndf_pct_dm_min, achieved["ndf_pct_dm"], "min", "% of DM")
    check("ca", "Calcium", profile.ca_pct_dm_min, achieved["ca_pct_dm"], "min", "% of DM")
    check("p", "Phosphorus", profile.p_pct_dm_min, achieved["p_pct_dm"], "min", "% of DM")
    check("ca_p_min", "Ca:P ratio (at least)", profile.ca_p_ratio_min, achieved["ca_p_ratio"], "min", "")
    check("ca_p_max", "Ca:P ratio (at most)", profile.ca_p_ratio_max, achieved["ca_p_ratio"], "max", "")
    check("forage", "Forage", profile.min_forage_pct_dm, achieved["forage_pct_dm"], "min", "% of DM")
    check("concentrate", "Concentrate", profile.max_concentrate_pct_dm, achieved["concentrate_pct_dm"], "max", "% of DM")
    out = {"feeds": rows, "as_fed_total_kg": round(sum(r["as_fed_kg"] for r in rows), 3),
           "achieved": {k: (None if v is None else round(v, 3)) for k, v in achieved.items()}, "checks": checks,
           "all_met": all(c["met"] for c in checks), "cost_per_head_day": round(cost, 2)}
    out.update(_unit_costs(profile, cost))
    return out


def _unit_costs(profile: Profile, cost: float) -> dict[str, Any]:
    return {"cost_per_kg_gain": round(cost / profile.target_adg_kg, 2) if profile.target_adg_kg else None,
            "cost_per_litre_milk": round(cost / profile.target_milk_l, 2) if profile.target_milk_l else None}


# ------------------------------------------------------------------------------------------------------ optimise
@dataclass
class _Model:
    feeds: list[Feed]
    cost: list[float]
    bounds: list[tuple[float, float]]
    a_ub: list[list[float]] = field(default_factory=list)
    b_ub: list[float] = field(default_factory=list)
    names: list[str] = field(default_factory=list)            # the name of each inequality row
    notes: list[str] = field(default_factory=list)


def _build(profile: Profile, feeds: list[Feed], dmi: float, head: int) -> _Model:
    n = len(feeds)
    bounds, cost = [], []
    for f in feeds:
        hi_pct = f.max_inclusion_pct_dm if f.max_inclusion_pct_dm is not None else DEFAULT_MAX_INCLUSION.get(f.kind, 20.0)
        hi = hi_pct / 100.0 * dmi
        if f.available_kg is not None:
            hi = min(hi, f.available_kg * f.dm_pct / 100.0 / max(head, 1))
        lo = (f.min_inclusion_pct_dm or 0.0) / 100.0 * dmi
        bounds.append((min(lo, hi), hi))
        cost.append(float(f.price_per_kg) / (f.dm_pct / 100.0))             # per kg of dry matter
    m = _Model(feeds, cost, bounds)

    def row(name: str, coeffs: list[float], limit: float):          # coeffs . x <= limit
        m.a_ub.append(coeffs)
        m.b_ub.append(limit)
        m.names.append(name)

    row("me", [-f.me_mj_per_kg_dm for f in feeds], -profile.me_mj_per_kg_dm_min * dmi)
    row("cp", [-f.cp_pct_dm / 100.0 for f in feeds], -profile.cp_pct_dm_min / 100.0 * dmi)
    for key, req, attr in (("ndf", profile.ndf_pct_dm_min, "ndf_pct_dm"), ("ca", profile.ca_pct_dm_min, "ca_pct_dm"), ("p", profile.p_pct_dm_min, "p_pct_dm")):
        if req is None:
            continue
        missing = [f.name for f in feeds if getattr(f, attr) is None]
        if missing:
            m.notes.append(f"{key.upper()} is not known for {', '.join(missing)}; counted as zero, so the ration is checked cautiously.")
        row(key, [-_v(getattr(f, attr)) / 100.0 for f in feeds], -req / 100.0 * dmi)
    if profile.ca_p_ratio_min is not None or profile.ca_p_ratio_max is not None:
        if any(f.ca_pct_dm is None or f.p_pct_dm is None for f in feeds):
            m.notes.append("The Ca:P ratio was not checked because some feeds have no calcium or phosphorus value.")
        else:
            if profile.ca_p_ratio_max is not None:
                row("ca_p_max", [f.ca_pct_dm - profile.ca_p_ratio_max * f.p_pct_dm for f in feeds], 0.0)
            if profile.ca_p_ratio_min is not None:
                row("ca_p_min", [profile.ca_p_ratio_min * f.p_pct_dm - f.ca_pct_dm for f in feeds], 0.0)
    if profile.min_forage_pct_dm is not None:
        row("forage", [-(1.0 if f.kind == "forage" else 0.0) for f in feeds], -profile.min_forage_pct_dm / 100.0 * dmi)
    if profile.max_concentrate_pct_dm is not None:
        row("concentrate", [1.0 if f.kind in ("concentrate", "by_product") else 0.0 for f in feeds], profile.max_concentrate_pct_dm / 100.0 * dmi)
    row("mineral", [1.0 if f.kind == "mineral" else 0.0 for f in feeds], MINERAL_CAP_PCT / 100.0 * dmi)
    return m


def _solve(m: _Model, dmi: float, drop: set[str] = frozenset(), objective: list[float] | None = None, maximise: bool = False):
    from scipy.optimize import linprog
    keep = [i for i, name in enumerate(m.names) if name not in drop]
    c = objective if objective is not None else m.cost
    if maximise:
        c = [-x for x in c]
    return linprog(c, A_ub=[m.a_ub[i] for i in keep] or None, b_ub=[m.b_ub[i] for i in keep] or None,
                   A_eq=[[1.0] * len(m.feeds)], b_eq=[dmi], bounds=m.bounds, method="highs")


_LABELS = {"me": "energy (ME)", "cp": "protein (CP)", "ndf": "fibre (NDF)", "ca": "calcium", "p": "phosphorus",
           "ca_p_max": "the Ca:P ratio (upper limit)", "ca_p_min": "the Ca:P ratio (lower limit)",
           "forage": "the minimum forage", "concentrate": "the maximum concentrate", "mineral": "the mineral cap"}


def optimise(profile: Profile, feeds: list[Feed], body_weight_kg: float, head: int = 1) -> dict[str, Any]:
    """The cheapest mix that meets the profile, or an explanation of why there is none."""
    dmi = dmi_kg(profile, body_weight_kg)
    if head < 1:
        raise RationError("Head count must be at least 1.")
    warnings: list[str] = []
    usable = []
    for f in feeds:
        if f.price_per_kg is None or f.price_per_kg < 0:
            warnings.append(f"{f.name} was left out: it has no price.")
        elif f.available_kg is not None and f.available_kg <= 0:
            warnings.append(f"{f.name} was left out: none is in stock.")
        else:
            usable.append(f)
    if not usable:
        raise RationError("No feed can be used: each one is unpriced or out of stock.")
    m = _build(profile, usable, dmi, head)
    warnings += m.notes
    res = _solve(m, dmi)
    base = {"body_weight_kg": body_weight_kg, "head": head, "dmi_kg": round(dmi, 3), "warnings": warnings,
            "profile": profile.name, "feeds_considered": [f.name for f in usable]}
    if res.status != 0:
        return {**base, "status": "infeasible", **_diagnose(m, usable, dmi, profile)}

    picked = [(f, float(x)) for f, x in zip(usable, res.x) if x > 0.005]
    quantities = [(f, as_fed_kg(f, x)) for f, x in picked]
    ev = evaluate(profile, quantities, body_weight_kg)
    for r, (f, x) in zip(ev["feeds"], picked):
        r["pct_of_dm"] = round(x / dmi * 100.0, 1)
        r["cost_per_head_day"] = round(as_fed_kg(f, x) * float(f.price_per_kg), 2)
        r["verified"] = f.verified
        r["group_as_fed_kg"] = round(r["as_fed_kg"] * head, 2)
    unverified = [f.name for f, _ in picked if not f.verified]
    if unverified:
        warnings.append("These feeds use typical values, not lab-verified ones: " + ", ".join(unverified) + ".")
    binding = [name for name, a, b in zip(m.names, m.a_ub, m.b_ub)
               if abs(sum(ai * xi for ai, xi in zip(a, res.x)) - b) < 1e-5]
    return {**base, "status": "optimal", **ev, "group_cost_per_day": round(ev["cost_per_head_day"] * head, 2),
            "group_as_fed_kg": round(ev["as_fed_total_kg"] * head, 2),
            "binding": [_LABELS.get(b, b) for b in binding], "confidence": "low" if unverified else "high"}


def _diagnose(m: _Model, feeds: list[Feed], dmi: float, profile: Profile) -> dict[str, Any]:
    """Which requirements cannot be met with these feeds, and the best the feeds can do on the nutrients."""
    blockers = []
    for name in m.names:
        if _solve(m, dmi, drop={name}).status == 0:
            blockers.append(name)
    best: dict[str, Any] = {}
    others = lambda nm: {x for x in m.names if x != nm}
    if "me" in blockers:
        r = _solve(m, dmi, drop=others("me") | {"me"}, objective=[f.me_mj_per_kg_dm for f in feeds], maximise=True)
        if r.status == 0:
            best["me_mj_per_kg_dm"] = round(-r.fun / dmi, 2)
    if "cp" in blockers:
        r = _solve(m, dmi, drop=others("cp") | {"cp"}, objective=[f.cp_pct_dm for f in feeds], maximise=True)
        if r.status == 0:
            best["cp_pct_dm"] = round(-r.fun / dmi, 2)
    if blockers:
        text = "No mix of these feeds can meet " + " and ".join(_LABELS.get(b, b) for b in blockers) + "."
    else:
        text = "No mix of these feeds meets all the requirements together (several limits interact). Add a feed, or relax a limit."
    return {"blockers": [_LABELS.get(b, b) for b in blockers], "best_achievable": best, "message": text,
            "required": {"me_mj_per_kg_dm": profile.me_mj_per_kg_dm_min, "cp_pct_dm": profile.cp_pct_dm_min}}
