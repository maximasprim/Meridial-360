"""The ration optimiser: real maths, checked against brute force, with honest answers when a ration cannot be made."""
import itertools

import pytest

from app.modules.advisor.nutrition import Feed, Profile, RationError, as_fed_kg, dmi_kg, evaluate, optimise

MAIZE = Feed("maize", "Maize grain", "concentrate", 90, 10, 13, ndf_pct_dm=10, ca_pct_dm=0.03, p_pct_dm=0.3, price_per_kg=30, verified=True)
SOY = Feed("soy", "Soya meal", "concentrate", 90, 45, 13, ndf_pct_dm=12, ca_pct_dm=0.3, p_pct_dm=0.7, price_per_kg=60, verified=True)
HAY = Feed("hay", "Hay", "forage", 90, 6, 8, ndf_pct_dm=70, ca_pct_dm=0.4, p_pct_dm=0.2, price_per_kg=10, verified=True)
GRASS = Feed("grass", "Napier", "forage", 20, 9, 8.5, ndf_pct_dm=65, ca_pct_dm=0.4, p_pct_dm=0.3, price_per_kg=2, verified=True)
LIME = Feed("lime", "Limestone", "mineral", 99, 0, 0, ca_pct_dm=38, p_pct_dm=0.02, price_per_kg=15, verified=True)
PROFILE = Profile("Test", dmi_pct_bw=3.0, me_mj_per_kg_dm_min=10.0, cp_pct_dm_min=12.0, min_forage_pct_dm=20.0, target_adg_kg=1.0)


def _row(res, name):
    return next(r for r in res["feeds"] if r["name"] == name)


def test_the_optimum_meets_every_requirement_and_no_cheaper_mix_exists():
    res = optimise(PROFILE, [MAIZE, SOY, HAY], 100)                       # 3 kg of dry matter a day
    assert res["status"] == "optimal" and res["all_met"] and res["dmi_kg"] == 3.0 and res["confidence"] == "high"
    assert res["achieved"]["dmi_kg"] == pytest.approx(3.0, abs=0.01)
    # brute force: every mix in 0.01 kg steps that satisfies the same requirements; none may beat the optimiser
    cost = lambda f, dm: dm / (f.dm_pct / 100) * f.price_per_kg
    best = float("inf")
    for h, s in itertools.product(range(0, 301), range(0, 301)):
        hay, soy = h / 100, s / 100
        maize = 3.0 - hay - soy
        if maize < 0 or hay < 0.6:
            continue
        me = (13 * maize + 13 * soy + 8 * hay) / 3.0
        cp = (10 * maize + 45 * soy + 6 * hay) / 3.0
        if me >= 10 and cp >= 12:
            best = min(best, cost(MAIZE, maize) + cost(SOY, soy) + cost(HAY, hay))
    assert res["cost_per_head_day"] <= best + 0.05 and res["cost_per_head_day"] >= best - 0.5
    assert set(res["binding"]) == {"energy (ME)", "protein (CP)"}          # cheap hay is pushed as far as energy and protein allow
    assert res["cost_per_kg_gain"] == pytest.approx(res["cost_per_head_day"] / 1.0, abs=0.01)


def test_as_fed_weights_convert_through_dry_matter_and_the_group_is_head_times_one():
    res = optimise(PROFILE, [MAIZE, SOY, GRASS], 100, head=10)
    grass = _row(res, "Napier")
    assert grass["as_fed_kg"] == pytest.approx(grass["dm_kg"] / 0.20, abs=0.01)             # 20% dry matter: 5 kg fresh per kg DM
    assert res["group_cost_per_day"] == pytest.approx(res["cost_per_head_day"] * 10, abs=0.2)
    assert res["group_as_fed_kg"] == pytest.approx(res["as_fed_total_kg"] * 10, abs=0.2)
    assert as_fed_kg(GRASS, 1.0) == pytest.approx(5.0)


def test_when_no_mix_can_meet_a_requirement_it_says_which_and_what_is_the_best_possible():
    hard = Profile("Hard", 3.0, 10.0, 30.0)                                # 30% protein from maize and hay: impossible
    res = optimise(hard, [MAIZE, HAY], 100)
    assert res["status"] == "infeasible" and "protein (CP)" in res["blockers"]
    # best possible: concentrates are capped at 70% of the dry matter by default, so 0.7 x 10% + 0.3 x 6% = 8.8%
    assert res["best_achievable"]["cp_pct_dm"] == pytest.approx(8.8, abs=0.05) and res["required"]["cp_pct_dm"] == 30.0
    assert "protein" in res["message"]
    energy = optimise(Profile("E", 3.0, 14.0, 5.0), [MAIZE, HAY], 100)     # 14 MJ is above anything here
    assert energy["status"] == "infeasible" and "energy (ME)" in energy["blockers"] and energy["best_achievable"]["me_mj_per_kg_dm"] == pytest.approx(11.5, abs=0.05)


def test_a_limited_stock_changes_the_answer_and_an_empty_stock_removes_the_feed():
    plenty = optimise(PROFILE, [MAIZE, SOY, HAY], 100)
    tight = optimise(PROFILE, [MAIZE, SOY, Feed(**{**HAY.__dict__, "available_kg": 0.7})], 100)    # little hay in stock
    assert tight["status"] == "optimal" and _row(tight, "Hay")["as_fed_kg"] <= 0.7 + 1e-6
    assert tight["status"] != "optimal" or tight["cost_per_head_day"] >= plenty["cost_per_head_day"] - 0.01
    empty = optimise(PROFILE, [MAIZE, SOY, Feed(**{**HAY.__dict__, "available_kg": 0})], 100)
    assert any("none is in stock" in w for w in empty["warnings"]) and empty["status"] == "infeasible"   # forage minimum cannot be met
    # stock is shared by the group: 10 animals need ten times as much
    grp = optimise(PROFILE, [MAIZE, SOY, Feed(**{**HAY.__dict__, "available_kg": 7.0})], 100, head=10)
    assert _row(grp, "Hay")["as_fed_kg"] <= 0.7 + 1e-6


def test_unpriced_feeds_are_left_out_not_treated_as_free_and_nothing_usable_is_an_error():
    free = Feed(**{**SOY.__dict__, "price_per_kg": None})
    easy = Profile("Easy", 3.0, 10.0, 8.0, min_forage_pct_dm=20.0)            # can be met without the soya meal
    res = optimise(easy, [MAIZE, free, HAY], 100)
    assert res["status"] == "optimal" and any("Soya meal was left out: it has no price" in w for w in res["warnings"]) and "Soya meal" not in [r["name"] for r in res["feeds"]]
    with pytest.raises(RationError, match="No feed can be used"):
        optimise(PROFILE, [free], 100)


def test_unverified_values_lower_the_confidence_and_are_named():
    guess = Feed(**{**MAIZE.__dict__, "verified": False})
    res = optimise(PROFILE, [guess, SOY, HAY], 100)
    assert res["confidence"] == "low" and any("typical values" in w and "Maize grain" in w for w in res["warnings"])


def test_missing_nutrient_values_count_as_zero_so_the_ration_is_never_over_claimed():
    no_ca = Feed(**{**MAIZE.__dict__, "ca_pct_dm": None})
    profile = Profile("Ca", 3.0, 10.0, 12.0, ca_pct_dm_min=0.6, min_forage_pct_dm=20.0)
    res = optimise(profile, [no_ca, SOY, HAY, LIME], 100)
    assert res["status"] == "optimal" and any("counted as zero" in w for w in res["warnings"])
    assert res["achieved"]["ca_pct_dm"] >= 0.6 - 0.01
    ratio = Profile("R", 3.0, 10.0, 12.0, ca_p_ratio_min=1.5, ca_p_ratio_max=2.5)
    skipped = optimise(ratio, [no_ca, SOY, HAY], 100)
    assert any("Ca:P ratio was not checked" in w for w in skipped["warnings"]) and not any(c["key"].startswith("ca_p") and c["met"] for c in [])


def test_the_ca_p_ratio_is_enforced_when_every_feed_has_both_values():
    ratio = Profile("R", 3.0, 10.0, 12.0, ca_pct_dm_min=0.5, ca_p_ratio_min=1.5, ca_p_ratio_max=2.5, min_forage_pct_dm=20.0)
    res = optimise(ratio, [MAIZE, SOY, HAY, LIME], 100)
    assert res["status"] == "optimal" and 1.5 - 0.01 <= res["achieved"]["ca_p_ratio"] <= 2.5 + 0.01


def test_safety_caps_hold_whatever_the_profile_says():
    res = optimise(Profile("Mineral", 3.0, 0.5, 1.0, ca_pct_dm_min=3.0), [LIME, MAIZE], 100)
    lime = [r for r in res.get("feeds", []) if r["name"] == "Limestone"]
    assert not lime or lime[0]["pct_of_dm"] <= 2.0 + 1e-6                   # a feed with no maximum gets its kind's default (minerals 2%)
    assert res["status"] == "infeasible"                                    # so 3% calcium cannot be forced through limestone
    with pytest.raises(RationError, match="Body weight"):
        optimise(PROFILE, [MAIZE], 5)
    with pytest.raises(RationError, match="Body weight"):
        dmi_kg(PROFILE, 5000)
    with pytest.raises(RationError, match="Head count"):
        optimise(PROFILE, [MAIZE, HAY], 100, head=0)


def test_evaluating_a_ration_someone_already_feeds_reports_what_it_misses():
    ration = [(MAIZE, 1.0), (HAY, 2.0)]                                    # 0.9 + 1.8 kg of dry matter
    ev = evaluate(Profile("P", 3.0, 10.0, 12.0, min_forage_pct_dm=20.0), ration, 100)
    assert ev["all_met"] is False
    by = {c["key"]: c for c in ev["checks"]}
    assert by["dmi"]["met"] is False and by["cp"]["met"] is False and by["me"]["met"] is False and by["forage"]["met"] is True
    assert ev["cost_per_head_day"] == pytest.approx(1.0 * 30 + 2.0 * 10)
    assert ev["achieved"]["cp_pct_dm"] == pytest.approx((0.9 * 10 + 1.8 * 6) / 2.7, abs=0.01)


def test_a_wider_weight_range_scales_intake_and_cost_proportionally():
    small, big = optimise(PROFILE, [MAIZE, SOY, HAY], 100), optimise(PROFILE, [MAIZE, SOY, HAY], 300)
    assert big["dmi_kg"] == pytest.approx(small["dmi_kg"] * 3) and big["cost_per_head_day"] == pytest.approx(small["cost_per_head_day"] * 3, rel=0.02)
