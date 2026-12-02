"""Managing what is inside a batch: see it, move animals between intake batches, take one out, change a sale line,
reverse a sale / cull / death. The ledgers are append-only, so every money correction must be an OFFSETTING row."""
import pytest
from sqlalchemy import text

pytestmark = pytest.mark.asyncio
H = lambda tok: {"Authorization": f"Bearer {tok}"}


async def _org(client, engine, name="Batch Farm", email="batch@example.com"):
    reg = await client.post("/api/v1/auth/register", json={
        "organization_name": name, "full_name": "Owner One", "email": email, "password": "supersecret123"})
    h = H(reg.json()["access_token"])
    farm = (await client.post("/api/v1/farms", json={"name": "Main"}, headers=h)).json()
    async with engine.begin() as c:
        await c.execute(text("UPDATE subscription_tiers SET max_animals = NULL"))
    return h, farm["id"]


async def _intake(client, h, farm, tags, *, day="2025-12-11", purchase="150000", head=3, cycle=None):
    body = {"delivered_on": day, "farm_id": farm, "head_purchased": head, "purchase_cost": purchase,
            "transport_cost": "0", "other_fees": "0", "handlers_cost": "0"}
    if cycle:
        body["production_cycle_id"] = cycle
    b = (await client.post("/api/v1/feedlot/intake-batches", headers=h, json=body)).json()
    r = await client.post(f"/api/v1/feedlot/intake-batches/{b['id']}/animals", headers=h, json={
        "animals": [{"animal_number": t, "entry_weight_kg": 200 + i} for i, t in enumerate(tags)]})
    assert r.status_code == 201, r.text
    return b


async def _animal_id(client, h, tag):
    items = (await client.get("/api/v1/livestock", headers=h)).json()
    items = items["items"] if isinstance(items, dict) else items
    return next(a["id"] for a in items if a["animal_number"] == tag)


async def _sale_batch(client, h, day="2026-06-22", price="320"):
    return (await client.post("/api/v1/feedlot/sale-batches", headers=h, json={"sold_on": day, "price_per_kg": price})).json()


async def _sell(client, h, batch_id, tag, kg=300, **extra):
    r = await client.post(f"/api/v1/feedlot/sale-batches/{batch_id}/sales", headers=h,
                          json={"entries": [{"animal_number": tag, "exit_weight_kg": kg, **extra}]})
    assert r.status_code == 201 or r.status_code == 200, r.text
    assert r.json()["sold"] == 1, r.json()
    sold = (await client.get(f"/api/v1/feedlot/sale-batches/{batch_id}/animals", headers=h)).json()
    return next(a for a in sold["animals"] if a["tag"] == tag)


async def _rows(engine, sql, **p):
    async with engine.connect() as c:
        return (await c.execute(text(sql), p)).all()


LEDGER = ("SELECT reference_type, transaction_type, amount FROM finance_transactions "
          "WHERE category='livestock_sale' ORDER BY created_at")


async def test_intake_batch_lists_its_animals_with_exit_state(client, engine):
    h, farm = await _org(client, engine)
    b = await _intake(client, h, farm, ["A01", "A02", "A03"])
    sb = await _sale_batch(client, h)
    await _sell(client, h, sb["id"], "A02")
    r = (await client.get(f"/api/v1/feedlot/intake-batches/{b['id']}/animals", headers=h)).json()
    assert [a["tag"] for a in r["animals"]] == ["A01", "A02", "A03"]
    assert (r["head_registered"], r["head_exited"], r["head_on_farm"]) == (3, 1, 2)
    a2 = next(a for a in r["animals"] if a["tag"] == "A02")
    assert a2["status"] == "sold" and a2["exit"]["exit_type"] == "sold" and a2["exit"]["sale_batch_number"] == sb["batch_number"]
    assert next(a for a in r["animals"] if a["tag"] == "A01")["exit"] is None


async def test_sale_batch_lists_its_animals_and_totals(client, engine):
    h, farm = await _org(client, engine)
    await _intake(client, h, farm, ["A01", "A02"], head=2)
    sb = await _sale_batch(client, h)
    await _sell(client, h, sb["id"], "A01", 300)
    await _sell(client, h, sb["id"], "A02", 310)
    r = (await client.get(f"/api/v1/feedlot/sale-batches/{sb['id']}/animals", headers=h)).json()
    assert r["head_sold"] == 2 and r["total_weight_kg"] == 610 and r["total_amount"] == 610 * 320
    assert all(a["payment"] == "cash" and a["locked_reason"] is None for a in r["animals"])
    assert (await client.get(f"/api/v1/feedlot/sale-batches/{sb['id']}/animals", headers={})).status_code == 401


async def test_transfer_moves_animal_and_takes_new_batch_cost_and_date(client, engine):
    h, farm = await _org(client, engine)
    b1 = await _intake(client, h, farm, ["A01", "A02"], head=2, purchase="100000", day="2025-12-11")        # 50,000 / head
    b2 = await _intake(client, h, farm, ["B01"], head=1, purchase="60000", day="2025-12-18")                 # 60,000 / head
    a1 = await _animal_id(client, h, "A01")
    b01 = await _animal_id(client, h, "B01")
    r = await client.post(f"/api/v1/feedlot/intake-batches/{b1['id']}/transfer", headers=h, json={
        "to_batch_id": b2["id"], "animal_ids": [a1, b01, "00000000-0000-0000-0000-000000000000"], "reason": "wrong batch"})
    assert r.status_code == 200, r.text
    res = {x["animal_id"]: x["status"] for x in r.json()["results"]}
    assert res[a1] == "moved" and res[b01] == "not_in_batch" and r.json()["moved"] == 1
    l1 = (await client.get(f"/api/v1/feedlot/intake-batches/{b1['id']}/animals", headers=h)).json()
    l2 = (await client.get(f"/api/v1/feedlot/intake-batches/{b2['id']}/animals", headers=h)).json()
    assert [a["tag"] for a in l1["animals"]] == ["A02"] and sorted(a["tag"] for a in l2["animals"]) == ["A01", "B01"]
    assert next(a for a in l2["animals"] if a["tag"] == "A01")["received_on"] == "2025-12-18"
    rows = await _rows(engine, "SELECT acquisition_cost, acquisition_date FROM animals WHERE animal_number='A01'")
    assert float(rows[0][0]) == 60000.0 and str(rows[0][1]) == "2025-12-18"
    assert (await client.post(f"/api/v1/feedlot/intake-batches/{b1['id']}/transfer", headers=h, json={
        "to_batch_id": b1["id"], "animal_ids": [a1]})).status_code == 422
    ev = await _rows(engine, "SELECT 1 FROM animal_events WHERE event_type='feedlot_batch_transferred'")
    assert len(ev) == 1
    audit = await _rows(engine, "SELECT 1 FROM audit_logs WHERE action='feedlot.batch_transfer'")
    assert len(audit) == 1


async def test_remove_animal_unlinks_but_keeps_it_and_blocks_one_that_left(client, engine):
    h, farm = await _org(client, engine)
    b = await _intake(client, h, farm, ["A01", "A02"], head=2)
    sb = await _sale_batch(client, h)
    ex = await _sell(client, h, sb["id"], "A02")
    a1, a2 = await _animal_id(client, h, "A01"), await _animal_id(client, h, "A02")
    r = (await client.post(f"/api/v1/feedlot/intake-batches/{b['id']}/remove-animals", headers=h,
                           json={"animal_ids": [a1, a2], "reason": "registered by mistake"})).json()
    st = {x["animal_id"]: x["status"] for x in r["results"]}
    assert st[a1] == "removed" and st[a2] == "has_exit" and r["removed"] == 1
    lst = (await client.get(f"/api/v1/feedlot/intake-batches/{b['id']}/animals", headers=h)).json()
    assert [a["tag"] for a in lst["animals"]] == ["A02"]
    assert await _animal_id(client, h, "A01")                    # still in the Livestock register
    # it can go straight back in
    link = (await client.post(f"/api/v1/feedlot/intake-batches/{b['id']}/link", headers=h,
                              json={"animals": [{"animal_id": a1}]})).json()
    assert link["linked"] == 1
    assert ex["exit_id"]


async def test_reverse_cash_sale_offsets_ledger_restores_animal_and_can_be_resold(client, engine):
    h, farm = await _org(client, engine)
    await _intake(client, h, farm, ["A01"], head=1)
    sb = await _sale_batch(client, h)
    ex = await _sell(client, h, sb["id"], "A01", 300)             # 300 kg x 320 = 96,000
    assert [(r[0], r[1], float(r[2])) for r in await _rows(engine, LEDGER)] == [("feedlot_sale", "income", 96000.0)]
    assert (await client.post(f"/api/v1/feedlot/exits/{ex['exit_id']}/reverse", headers=h, json={"reason": "x"})).status_code == 422   # reason too short

    r = await client.post(f"/api/v1/feedlot/exits/{ex['exit_id']}/reverse", headers=h, json={"reason": "wrong animal sold"})
    assert r.status_code == 200, r.text
    assert r.json()["restored_status"] == "active" and r.json()["ledger"] == "cash_income_reversed"
    ledger = [(r[0], float(r[2])) for r in await _rows(engine, LEDGER)]
    assert ledger == [("feedlot_sale", 96000.0), ("feedlot_sale_void", -96000.0)] and sum(a for _, a in ledger) == 0
    assert (await _rows(engine, "SELECT status FROM animals WHERE animal_number='A01'"))[0][0] == "active"
    assert (await _rows(engine, "SELECT count(*) FROM feedlot_exits"))[0][0] == 0
    snap = (await _rows(engine, "SELECT exit_type, amount, reason, kind FROM feedlot_exit_reversals"))[0]
    assert (snap[0], float(snap[1]), snap[2], snap[3]) == ("sold", 96000.0, "wrong animal sold", "reversed")
    assert (await client.get(f"/api/v1/feedlot/sale-batches/{sb['id']}/animals", headers=h)).json()["head_sold"] == 0
    assert [b["head_sold"] for b in (await client.get("/api/v1/feedlot/sale-batches", headers=h)).json()] == [0]
    # the same exit cannot be reversed twice
    assert (await client.post(f"/api/v1/feedlot/exits/{ex['exit_id']}/reverse", headers=h, json={"reason": "again"})).status_code == 404
    # ...and the animal can be sold again, posting once more
    again = await _sell(client, h, sb["id"], "A01", 310)
    assert again["exit_id"] != ex["exit_id"]
    assert sum(float(r[2]) for r in await _rows(engine, LEDGER)) == 310 * 320
    # the database itself refuses a second reversal row for one sale
    async with engine.begin() as c:
        with pytest.raises(Exception):
            for _ in range(2):
                await c.execute(text("INSERT INTO finance_transactions (id, organization_id, transaction_type, category, amount, currency, "
                                     "reference_type, reference_id, transaction_date, created_at) SELECT gen_random_uuid(), organization_id, 'income', "
                                     "'livestock_sale', -1, 'KES', 'feedlot_sale_void', reference_id, current_date, now() "
                                     "FROM finance_transactions WHERE reference_type='feedlot_sale_void' LIMIT 1"))


async def test_reverse_credit_sale_cancels_the_charge_and_refuses_once_paid(client, engine):
    h, farm = await _org(client, engine)
    await _intake(client, h, farm, ["A01", "A02"], head=2)
    cust = (await client.post("/api/v1/customers", headers=h, json={"name": "Buyer Ltd", "phone": "0712000111"})).json()["id"]
    sb = await _sale_batch(client, h)
    ex1 = await _sell(client, h, sb["id"], "A01", 300, customer_id=cust)       # 96,000 on account
    ex2 = await _sell(client, h, sb["id"], "A02", 300, customer_id=cust)
    assert (await client.get("/api/v1/receivables/balances", headers=h)).json()["total_outstanding"] == 192000.0

    r = await client.post(f"/api/v1/feedlot/exits/{ex1['exit_id']}/reverse", headers=h, json={"reason": "buyer rejected it"})
    assert r.status_code == 200 and r.json()["ledger"] == "customer_charge_cancelled"
    assert (await client.get("/api/v1/receivables/balances", headers=h)).json()["total_outstanding"] == 96000.0
    wo = await _rows(engine, "SELECT entry_type, amount, reference_type FROM account_entries WHERE entry_type='writeoff'")
    assert [(w[0], float(w[1]), w[2]) for w in wo] == [("writeoff", 96000.0, "feedlot_sale_void")]
    assert len(await _rows(engine, "SELECT 1 FROM finance_transactions WHERE category='livestock_sale'")) == 0   # credit sale: no income yet

    # the customer pays against sale 2: it can no longer be reversed here, and nothing changes
    pay = await client.post("/api/v1/receivables/payments", headers=h, json={
        "customer_id": cust, "amount": 50000, "entry_date": "2026-06-25", "method": "cash",
        "reference_type": "feedlot_sale", "reference_id": ex2["exit_id"]})
    assert pay.status_code == 201, pay.text
    listed = (await client.get(f"/api/v1/feedlot/sale-batches/{sb['id']}/animals", headers=h)).json()["animals"]
    assert listed[0]["settled_amount"] == 50000.0 and "Receivables" in listed[0]["locked_reason"]
    blocked = await client.post(f"/api/v1/feedlot/exits/{ex2['exit_id']}/reverse", headers=h, json={"reason": "changed my mind"})
    assert blocked.status_code == 409 and "Receivables" in blocked.json()["detail"]
    assert (await _rows(engine, "SELECT status FROM animals WHERE animal_number='A02'"))[0][0] == "sold"
    assert (await _rows(engine, "SELECT count(*) FROM feedlot_exits"))[0][0] == 1


async def test_edit_sale_price_reverses_and_reposts_together(client, engine):
    h, farm = await _org(client, engine)
    await _intake(client, h, farm, ["A01"], head=1)
    sb = await _sale_batch(client, h)
    ex = await _sell(client, h, sb["id"], "A01", 300)             # 96,000
    r = await client.patch(f"/api/v1/feedlot/exits/{ex['exit_id']}", headers=h, json={"reason": "price agreed later", "price_per_kg": 330})
    assert r.status_code == 200, r.text
    assert r.json()["amount"] == 99000.0 and r.json()["exit_id"] != ex["exit_id"]
    assert [(x[0], float(x[2])) for x in await _rows(engine, LEDGER)] == [
        ("feedlot_sale", 96000.0), ("feedlot_sale_void", -96000.0), ("feedlot_sale", 99000.0)]
    now = (await client.get(f"/api/v1/feedlot/sale-batches/{sb['id']}/animals", headers=h)).json()
    assert now["head_sold"] == 1 and now["total_amount"] == 99000.0 and now["animals"][0]["price_per_kg"] == 330.0
    assert (await _rows(engine, "SELECT status FROM animals WHERE animal_number='A01'"))[0][0] == "sold"
    assert (await _rows(engine, "SELECT kind FROM feedlot_exit_reversals"))[0][0] == "edited"

    # salesperson only: nothing in the ledger depends on it, so nothing is posted
    n = len(await _rows(engine, LEDGER))
    sp = await client.patch(f"/api/v1/feedlot/exits/{r.json()['exit_id']}", headers=h, json={"reason": "typo", "salesperson": "Wanjiru"})
    assert sp.status_code == 200 and sp.json()["ledger"] == "unchanged" and len(await _rows(engine, LEDGER)) == n

    # a bad edit changes nothing at all (no price anywhere would make the new sale impossible)
    bad = await client.patch(f"/api/v1/feedlot/exits/{r.json()['exit_id']}", headers=h, json={"reason": "bad", "exit_weight_kg": 0})
    assert bad.status_code == 422 and len(await _rows(engine, LEDGER)) == n


async def test_move_a_sale_line_to_another_sale_batch_takes_its_date(client, engine):
    h, farm = await _org(client, engine)
    await _intake(client, h, farm, ["A01"], head=1)
    s1, s2 = await _sale_batch(client, h, "2026-06-22"), await _sale_batch(client, h, "2026-07-13", "320")
    ex = await _sell(client, h, s1["id"], "A01", 300)
    r = await client.patch(f"/api/v1/feedlot/exits/{ex['exit_id']}", headers=h, json={"reason": "left with the later truck", "sale_batch_id": s2["id"]})
    assert r.status_code == 200, r.text
    assert (await client.get(f"/api/v1/feedlot/sale-batches/{s1['id']}/animals", headers=h)).json()["head_sold"] == 0
    moved = (await client.get(f"/api/v1/feedlot/sale-batches/{s2['id']}/animals", headers=h)).json()
    assert moved["head_sold"] == 1 and moved["animals"][0]["exit_date"] == "2026-07-13"
    dates = [str(x[0]) for x in await _rows(engine, "SELECT transaction_date FROM finance_transactions WHERE reference_type='feedlot_sale' ORDER BY created_at")]
    assert dates == ["2026-06-22", "2026-07-13"]                       # the new posting is dated on the new sale day
    assert sum(float(x[2]) for x in await _rows(engine, LEDGER)) == 96000.0


async def test_reverse_a_cull_or_death_restores_the_animal_with_no_ledger_rows(client, engine):
    h, farm = await _org(client, engine)
    b = await _intake(client, h, farm, ["A01"], head=1)
    a1 = await _animal_id(client, h, "A01")
    c = await client.post(f"/api/v1/feedlot/animals/{a1}/cull", headers=h, json={"exit_type": "died", "exit_date": "2026-02-01", "reason": "bloat"})
    assert c.status_code == 201, c.text
    assert (await _rows(engine, "SELECT status FROM animals WHERE animal_number='A01'"))[0][0] == "deceased"
    lst = (await client.get(f"/api/v1/feedlot/intake-batches/{b['id']}/animals", headers=h)).json()["animals"][0]
    r = await client.post(f"/api/v1/feedlot/exits/{lst['exit']['exit_id']}/reverse", headers=h, json={"reason": "it was found alive"})
    assert r.status_code == 200 and r.json()["ledger"] == "none" and r.json()["restored_status"] == "active"
    assert (await _rows(engine, "SELECT status FROM animals WHERE animal_number='A01'"))[0][0] == "active"
    assert (await _rows(engine, "SELECT count(*) FROM finance_transactions WHERE reference_type='feedlot_sale_void'"))[0][0] == 0


async def test_closed_cycle_is_frozen_and_reversed_sale_stays_in_its_cycle(client, engine):
    h, farm = await _org(client, engine)
    cyc = (await client.post("/api/v1/production-cycles", json={"name": "Cycle 1", "status": "running"}, headers=h)).json()["id"]
    await _intake(client, h, farm, ["A01", "A02"], head=2, cycle=cyc)
    sb = await _sale_batch(client, h)
    e1 = await _sell(client, h, sb["id"], "A01", 300)
    e2 = await _sell(client, h, sb["id"], "A02", 300)
    # reverse one: its original and reversing rows both still belong to the cycle and net to zero THERE
    assert (await client.post(f"/api/v1/feedlot/exits/{e1['exit_id']}/reverse", headers=h, json={"reason": "wrong animal"})).status_code == 200
    in_cycle = (await client.get(f"/api/v1/finance/transactions?category=livestock_sale&production_cycle_id={cyc}", headers=h)).json()
    in_cycle = in_cycle["items"] if isinstance(in_cycle, dict) else in_cycle
    by_ref = sorted((t["reference_type"], float(t["amount"])) for t in in_cycle)
    assert by_ref == [("feedlot_sale", 96000.0), ("feedlot_sale", 96000.0), ("feedlot_sale_void", -96000.0)]
    unassigned = (await client.get("/api/v1/finance/transactions?category=livestock_sale&production_cycle_id=unassigned", headers=h)).json()
    unassigned = unassigned["items"] if isinstance(unassigned, dict) else unassigned
    assert unassigned == []
    # freeze the cycle: nothing in it can be reversed, edited, moved or removed
    assert (await client.post(f"/api/v1/production-cycles/{cyc}/close", json={"force": True}, headers=h)).status_code == 200
    blocked = await client.post(f"/api/v1/feedlot/exits/{e2['exit_id']}/reverse", headers=h, json={"reason": "too late now"})
    assert blocked.status_code == 409 and "closed" in blocked.json()["detail"].lower()
    edit = await client.patch(f"/api/v1/feedlot/exits/{e2['exit_id']}", headers=h, json={"reason": "too late now", "price_per_kg": 400})
    assert edit.status_code == 409
    assert (await _rows(engine, "SELECT count(*) FROM feedlot_exits"))[0][0] == 1


async def test_delete_sale_batch_only_when_empty(client, engine):
    h, farm = await _org(client, engine)
    await _intake(client, h, farm, ["A01"], head=1)
    sb = await _sale_batch(client, h)
    ex = await _sell(client, h, sb["id"], "A01")
    assert (await client.delete(f"/api/v1/feedlot/sale-batches/{sb['id']}", headers=h)).status_code == 409
    await client.post(f"/api/v1/feedlot/exits/{ex['exit_id']}/reverse", headers=h, json={"reason": "undo it"})
    assert (await client.delete(f"/api/v1/feedlot/sale-batches/{sb['id']}", headers=h)).status_code == 204


async def test_another_organisation_cannot_touch_these_records(client, engine):
    h, farm = await _org(client, engine)
    b = await _intake(client, h, farm, ["A01"], head=1)
    sb = await _sale_batch(client, h)
    ex = await _sell(client, h, sb["id"], "A01")
    other, _ = await _org(client, engine, name="Other Farm", email="other@example.com")
    assert (await client.get(f"/api/v1/feedlot/intake-batches/{b['id']}/animals", headers=other)).status_code == 404
    assert (await client.get(f"/api/v1/feedlot/sale-batches/{sb['id']}/animals", headers=other)).status_code == 404
    assert (await client.post(f"/api/v1/feedlot/exits/{ex['exit_id']}/reverse", headers=other, json={"reason": "not mine"})).status_code == 404
    assert (await client.patch(f"/api/v1/feedlot/exits/{ex['exit_id']}", headers=other, json={"reason": "not mine", "price_per_kg": 1})).status_code == 404
