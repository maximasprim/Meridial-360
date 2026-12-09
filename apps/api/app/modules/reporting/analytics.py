"""Chart-ready analytics for one organization (GET /reports/analytics).

Design notes
  * Every figure is a grouped aggregate computed in the database and scoped to
    the organization - no per-row Python loops, so cost doesn't grow with data.
  * Money agrees with the existing dashboard cards: income/expense come from the
    same finance ledger (finance_transactions) the cards use.
  * Months are calendar months in the *organization's* timezone, so a sale made
    at 23:30 on the 31st lands in the right month for a Kenyan farm.
  * Series are zero-filled over the whole window; nothing is silently skipped.
"""
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.timeseries import key_of, month_keys, month_start
from app.modules.commerce.models import Order
from app.modules.crops.models import INACTIVE_PLANTING_STATUSES, CropPlanting, CropSale, HarvestRecord
from app.modules.dairy.models import MilkProductionRecord
from app.modules.feedlot.models import FeedlotAnimal, FeedlotExit
from app.modules.finance.models import FinanceTransaction
from app.modules.health.models import HealthRecord
from app.modules.identity.models import Organization
from app.modules.inventory.models import InventoryItem, StockMovement
from app.modules.livestock.models import INACTIVE_STATUSES, Animal
from app.modules.payments.models import Payment
from app.modules.reporting import analytics_schemas as s
from app.modules.cycles import resolve as cyc_resolve
from app.modules.cycles.deps import CycleSel, cond as _ccond

# Same set of order statuses the profitability report treats as "a real sale".
REVENUE_ORDER_STATUSES = ("paid", "processing", "ready_for_fulfillment", "dispatched", "delivered", "completed")
ZERO = Decimal("0")
TWO_PLACES = Decimal("0.01")
MILK_WINDOW_DAYS = 30


def _money(value) -> Decimal:
    return Decimal(value or 0).quantize(TWO_PLACES)


async def resolve_timezone(db: AsyncSession, org_id: uuid.UUID) -> tuple[str, date]:
    """The org's timezone (falling back to the platform default, then UTC) and
    today's date there. Names are validated against Postgres' own tz table, so a
    bad value in the DB can never produce an error."""
    configured = (await db.execute(select(Organization.timezone).where(Organization.id == org_id))).scalar_one_or_none()
    for candidate in (configured, get_settings().DEFAULT_TIMEZONE, "UTC"):
        if not candidate:
            continue
        known = (await db.execute(
            text("SELECT 1 FROM pg_timezone_names WHERE name = :n LIMIT 1"), {"n": candidate}
        )).scalar_one_or_none()
        if known:
            today = (await db.execute(
                text("SELECT CAST(timezone(CAST(:tz AS text), now()) AS date)"), {"tz": candidate}
            )).scalar_one()
            return candidate, today
    return "UTC", date.today()


def _local_ym(column, tz: str):
    """(year, month) of a timestamptz column as seen in `tz`."""
    local = func.timezone(tz, column)
    return func.extract("year", local), func.extract("month", local)


def _local_bounds(start: date, end: date) -> tuple[datetime, datetime]:
    """Naive local datetimes [start 00:00, end+1day 00:00) for comparing against timezone(tz, col)."""
    return datetime(start.year, start.month, start.day), datetime(end.year, end.month, end.day) + timedelta(days=1)


def _ranked(mapping: dict[str, Decimal]) -> list[s.LabelAmount]:
    return [s.LabelAmount(key=k, amount=_money(v)) for k, v in sorted(mapping.items(), key=lambda kv: kv[1], reverse=True)]


# --- sections ---------------------------------------------------------------

async def _finance(db, org_id, keys: list[str], start: date, end: date, cycle: CycleSel | None = None) -> s.FinanceAnalytics:
    year = func.extract("year", FinanceTransaction.transaction_date)
    month = func.extract("month", FinanceTransaction.transaction_date)
    rows = (await db.execute(
        select(year, month, FinanceTransaction.transaction_type, FinanceTransaction.category, func.sum(FinanceTransaction.amount))
        .where(
            FinanceTransaction.organization_id == org_id,
            FinanceTransaction.transaction_date >= start,
            FinanceTransaction.transaction_date <= end,
        )
        .where(*([] if cycle is None else [cyc_resolve.ledger_cond(cycle)]))
        .group_by(year, month, FinanceTransaction.transaction_type, FinanceTransaction.category)
    )).all()

    income = {k: ZERO for k in keys}
    expense = {k: ZERO for k in keys}
    income_cat: dict[str, Decimal] = {}
    expense_cat: dict[str, Decimal] = {}
    for y, m, kind, category, total in rows:
        key, amount = key_of(y, m), Decimal(total)
        if kind == "income":
            income[key] += amount
            income_cat[category] = income_cat.get(category, ZERO) + amount
        else:
            expense[key] += amount
            expense_cat[category] = expense_cat.get(category, ZERO) + amount

    total_income, total_expense = sum(income.values(), ZERO), sum(expense.values(), ZERO)
    return s.FinanceAnalytics(
        monthly=[s.MonthlyFinance(month=k, income=_money(income[k]), expense=_money(expense[k]), net=_money(income[k] - expense[k])) for k in keys],
        total_income=_money(total_income), total_expense=_money(total_expense), net=_money(total_income - total_expense),
        income_by_category=_ranked(income_cat), expense_by_category=_ranked(expense_cat),
    )


async def _sales(db, org_id, tz: str, keys: list[str], start: date, end: date, cycle: CycleSel | None = None) -> s.SalesAnalytics:
    lo, hi = _local_bounds(start, end)
    local_created = func.timezone(tz, Order.created_at)
    year, month = _local_ym(Order.created_at, tz)

    revenue_rows = (await db.execute(
        select(year, month, func.count(Order.id), func.coalesce(func.sum(Order.total_amount), 0))
        .where(Order.organization_id == org_id, Order.status.in_(REVENUE_ORDER_STATUSES), local_created >= lo, local_created < hi)
        .group_by(year, month)
    )).all()
    orders = {k: 0 for k in keys}
    revenue = {k: ZERO for k in keys}
    for y, m, count, total in revenue_rows:
        orders[key_of(y, m)] += count
        revenue[key_of(y, m)] += Decimal(total)

    status_rows = (await db.execute(
        select(Order.status, func.count(Order.id))
        .where(Order.organization_id == org_id, local_created >= lo, local_created < hi)
        .group_by(Order.status).order_by(func.count(Order.id).desc())
    )).all()

    local_completed = func.timezone(tz, Payment.completed_at)
    provider_rows = (await db.execute(
        select(Payment.provider, func.coalesce(func.sum(Payment.amount), 0), func.count(Payment.id))
        .where(Payment.organization_id == org_id, Payment.status == "successful", local_completed >= lo, local_completed < hi)
        .group_by(Payment.provider).order_by(func.sum(Payment.amount).desc())
    )).all()

    # Animals sold outside the web shop (recorded in the feedlot, by hand or by worksheet import).
    # Counted by sale date from the feedlot's own records, so this does not depend on Finance sync.
    fl_head = {k: 0 for k in keys}
    fl_revenue = {k: ZERO for k in keys}
    fl_year = func.extract("year", FeedlotExit.exit_date)
    fl_month = func.extract("month", FeedlotExit.exit_date)
    fl_rows = (await db.execute(
        select(fl_year, fl_month, func.count(FeedlotExit.id), func.coalesce(func.sum(FeedlotExit.amount), 0))
        .where(FeedlotExit.organization_id == org_id, FeedlotExit.exit_type == "sold", FeedlotExit.amount > 0,
               FeedlotExit.exit_date >= start, FeedlotExit.exit_date <= end,
               *([] if cycle is None else [_ccond(cyc_resolve.exit_cycle(FeedlotExit.id), cycle)]))
        .group_by(fl_year, fl_month)
    )).all()
    for y, m, count, total in fl_rows:
        k = key_of(y, m)
        if k in fl_head:
            fl_head[k] += count
            fl_revenue[k] += Decimal(total)
    feedlot_head, feedlot_revenue = sum(fl_head.values()), sum(fl_revenue.values(), ZERO)

    # What was spent buying those bulls: landed cost per head (the same figure Finance books as the
    # purchase expense and the profitability report counts as cost), bucketed by delivery date.
    fp_head = {k: 0 for k in keys}
    fp_cost = {k: ZERO for k in keys}
    fp_year = func.extract("year", FeedlotAnimal.received_on)
    fp_month = func.extract("month", FeedlotAnimal.received_on)
    fp_rows = (await db.execute(
        select(fp_year, fp_month, func.count(FeedlotAnimal.id), func.coalesce(func.sum(Animal.acquisition_cost), 0))
        .join(Animal, Animal.id == FeedlotAnimal.animal_id)
        .where(FeedlotAnimal.organization_id == org_id, Animal.acquisition_cost > 0,
               FeedlotAnimal.received_on >= start, FeedlotAnimal.received_on <= end,
               *([] if cycle is None else [_ccond(cyc_resolve.animal_cycle(FeedlotAnimal.animal_id), cycle)]))
        .group_by(fp_year, fp_month)
    )).all()
    for y, m, count, total in fp_rows:
        k = key_of(y, m)
        if k in fp_head:
            fp_head[k] += count
            fp_cost[k] += Decimal(total)
    purchase_head, purchase_cost = sum(fp_head.values()), sum(fp_cost.values(), ZERO)

    # Crop produce sold off the web shop (voided entries were corrections and don't count).
    cs_count = {k: 0 for k in keys}
    cs_revenue = {k: ZERO for k in keys}
    cs_year = func.extract("year", CropSale.sale_date)
    cs_month = func.extract("month", CropSale.sale_date)
    cs_rows = (await db.execute(
        select(cs_year, cs_month, func.count(CropSale.id), func.coalesce(func.sum(CropSale.amount), 0))
        .where(CropSale.organization_id == org_id, CropSale.voided_at.is_(None),
               CropSale.sale_date >= start, CropSale.sale_date <= end)
        .group_by(cs_year, cs_month)
    )).all()
    for y, m, count, total in cs_rows:
        k = key_of(y, m)
        if k in cs_count:
            cs_count[k] += count
            cs_revenue[k] += Decimal(total)
    crop_count, crop_revenue = sum(cs_count.values()), sum(cs_revenue.values(), ZERO)

    total_orders, total_revenue = sum(orders.values()), sum(revenue.values(), ZERO)
    return s.SalesAnalytics(
        monthly=[s.MonthlySales(month=k, orders=orders[k], revenue=_money(revenue[k]),
                                feedlot_head=fl_head[k], feedlot_revenue=_money(fl_revenue[k]),
                                feedlot_purchase_head=fp_head[k], feedlot_purchases=_money(fp_cost[k]),
                                crop_sales=cs_count[k], crop_sales_revenue=_money(cs_revenue[k])) for k in keys],
        feedlot_head=feedlot_head, feedlot_revenue=_money(feedlot_revenue),
        combined_revenue=_money(total_revenue + feedlot_revenue + crop_revenue),
        feedlot_purchase_head=purchase_head, feedlot_purchases=_money(purchase_cost),
        crop_sales=crop_count, crop_sales_revenue=_money(crop_revenue),
        orders_by_status=[s.LabelCount(key=k, count=c) for k, c in status_rows],
        payments_by_provider=[s.ProviderTotal(key=p, amount=_money(a), count=c) for p, a, c in provider_rows],
        total_orders=total_orders, total_revenue=_money(total_revenue),
        average_order_value=_money(total_revenue / total_orders) if total_orders else ZERO.quantize(TWO_PLACES),
    )


async def _herd(db, org_id, cycle: CycleSel | None = None) -> s.HerdAnalytics:
    scope = [] if cycle is None else [Animal.id.in_(cyc_resolve.animal_ids_in(org_id, cycle))]
    status_rows = (await db.execute(
        select(Animal.status, func.count(Animal.id)).where(Animal.organization_id == org_id, Animal.status != "voided", *scope)
        .group_by(Animal.status).order_by(func.count(Animal.id).desc())
    )).all()
    species_rows = (await db.execute(
        select(Animal.species, func.count(Animal.id))
        .where(Animal.organization_id == org_id, Animal.status.not_in(INACTIVE_STATUSES), *scope)
        .group_by(Animal.species).order_by(func.count(Animal.id).desc())
    )).all()
    total = sum(c for _, c in status_rows)
    active = sum(c for k, c in status_rows if k not in INACTIVE_STATUSES)
    return s.HerdAnalytics(
        total=total, active=active,
        by_species=[s.LabelCount(key=k, count=c) for k, c in species_rows],
        by_status=[s.LabelCount(key=k, count=c) for k, c in status_rows],
    )


async def _dairy(db, org_id, today: date) -> s.DairyAnalytics:
    first = today - timedelta(days=MILK_WINDOW_DAYS - 1)
    rows = (await db.execute(
        select(MilkProductionRecord.production_date, MilkProductionRecord.rejected, func.sum(MilkProductionRecord.quantity_liters))
        .where(MilkProductionRecord.organization_id == org_id, MilkProductionRecord.production_date >= first, MilkProductionRecord.production_date <= today)
        .group_by(MilkProductionRecord.production_date, MilkProductionRecord.rejected)
    )).all()
    per_day = {first + timedelta(days=i): ZERO for i in range(MILK_WINDOW_DAYS)}
    rejected = ZERO
    for day, was_rejected, liters in rows:
        if was_rejected:
            rejected += Decimal(liters)
        else:
            per_day[day] += Decimal(liters)
    total = sum(per_day.values(), ZERO)
    return s.DairyAnalytics(
        daily=[s.DailyMilk(date=d, liters=_money(v)) for d, v in per_day.items()],
        total_liters=_money(total), average_per_day=_money(total / MILK_WINDOW_DAYS), rejected_liters=_money(rejected),
    )


async def _crops(db, org_id, tz: str, keys: list[str], start: date, end: date, cycle: CycleSel | None = None) -> s.CropAnalytics:
    cscope = [] if cycle is None else [_ccond(CropPlanting.production_cycle_id, cycle)]
    status_rows = (await db.execute(
        select(CropPlanting.status, func.count(CropPlanting.id)).where(CropPlanting.organization_id == org_id, *cscope)
        .group_by(CropPlanting.status).order_by(func.count(CropPlanting.id).desc())
    )).all()
    type_rows = (await db.execute(
        select(CropPlanting.crop_type, func.count(CropPlanting.id), func.coalesce(func.sum(CropPlanting.area_size), 0))
        .where(CropPlanting.organization_id == org_id, CropPlanting.status.not_in(INACTIVE_PLANTING_STATUSES), *cscope)
        .group_by(CropPlanting.crop_type).order_by(func.count(CropPlanting.id).desc())
    )).all()

    # HarvestRecord has no organization_id of its own - scope it through its planting.
    lo, hi = _local_bounds(start, end)
    local_harvested = func.timezone(tz, HarvestRecord.harvested_at)
    in_window = (CropPlanting.organization_id == org_id, local_harvested >= lo, local_harvested < hi, *cscope)
    unit_rows = (await db.execute(
        select(HarvestRecord.unit, func.sum(HarvestRecord.quantity), func.count(HarvestRecord.id))
        .join(CropPlanting, CropPlanting.id == HarvestRecord.planting_id).where(*in_window)
        .group_by(HarvestRecord.unit).order_by(func.count(HarvestRecord.id).desc())
    )).all()
    year, month = _local_ym(HarvestRecord.harvested_at, tz)
    month_rows = (await db.execute(
        select(year, month, func.count(HarvestRecord.id))
        .join(CropPlanting, CropPlanting.id == HarvestRecord.planting_id).where(*in_window).group_by(year, month)
    )).all()
    harvests = {k: 0 for k in keys}
    for y, m, c in month_rows:
        harvests[key_of(y, m)] += c

    total = sum(c for _, c in status_rows)
    active = sum(c for k, c in status_rows if k not in INACTIVE_PLANTING_STATUSES)
    return s.CropAnalytics(
        total=total, active=active,
        by_status=[s.LabelCount(key=k, count=c) for k, c in status_rows],
        by_type=[s.CropTypeStat(key=k, plantings=c, area=_money(a)) for k, c, a in type_rows],
        harvest_by_unit=[s.HarvestUnitTotal(unit=u, quantity=_money(q), records=c) for u, q, c in unit_rows],
        harvests_monthly=[s.MonthlyCount(month=k, count=harvests[k]) for k in keys],
    )


async def _inventory(db, org_id) -> s.InventoryAnalytics:
    """Same valuation rule as the dashboard card (stock x most recent purchase
    cost, ignoring items with no stock or no known cost), computed in two
    grouped queries instead of two queries per item."""
    items = (await db.execute(select(InventoryItem.id, InventoryItem.category).where(InventoryItem.organization_id == org_id))).all()
    stock = dict((await db.execute(
        select(StockMovement.item_id, func.sum(StockMovement.quantity)).where(StockMovement.organization_id == org_id).group_by(StockMovement.item_id)
    )).all())
    last_cost = dict((await db.execute(
        select(StockMovement.item_id, StockMovement.unit_cost)
        .where(StockMovement.organization_id == org_id, StockMovement.unit_cost.is_not(None))
        .distinct(StockMovement.item_id).order_by(StockMovement.item_id, StockMovement.moved_at.desc())
    )).all())

    counts: dict[str, int] = {}
    values: dict[str, Decimal] = {}
    for item_id, category in items:
        counts[category] = counts.get(category, 0) + 1
        qty, cost = Decimal(stock.get(item_id) or 0), last_cost.get(item_id)
        if qty > 0 and cost:
            values[category] = values.get(category, ZERO) + qty * Decimal(cost)
    by_category = sorted(
        (s.InventoryCategoryStat(key=c, items=n, value=_money(values.get(c, ZERO))) for c, n in counts.items()),
        key=lambda x: x.value, reverse=True,
    )
    return s.InventoryAnalytics(total_items=len(items), total_value=_money(sum(values.values(), ZERO)), by_category=by_category)


async def _health(db, org_id, tz: str, keys: list[str], start: date, end: date) -> s.HealthAnalytics:
    lo, hi = _local_bounds(start, end)
    local_performed = func.timezone(tz, HealthRecord.performed_at)
    in_window = (HealthRecord.organization_id == org_id, local_performed >= lo, local_performed < hi)
    type_rows = (await db.execute(
        select(HealthRecord.record_type, func.count(HealthRecord.id)).where(*in_window)
        .group_by(HealthRecord.record_type).order_by(func.count(HealthRecord.id).desc())
    )).all()
    year, month = _local_ym(HealthRecord.performed_at, tz)
    cost_rows = (await db.execute(
        select(year, month, func.coalesce(func.sum(HealthRecord.cost), 0)).where(*in_window).group_by(year, month)
    )).all()
    cost = {k: ZERO for k in keys}
    for y, m, total in cost_rows:
        cost[key_of(y, m)] += Decimal(total)
    return s.HealthAnalytics(
        total_records=sum(c for _, c in type_rows), total_cost=_money(sum(cost.values(), ZERO)),
        by_type=[s.LabelCount(key=k, count=c) for k, c in type_rows],
        cost_monthly=[s.MonthlyAmount(month=k, amount=_money(cost[k])) for k in keys],
    )


# --- entry point ------------------------------------------------------------

async def _months_covering_cycle(db: AsyncSession, org_id: uuid.UUID, months: int, cycle: CycleSel, today: date) -> int:
    """At least `months`, widened (up to the 24-month limit) to reach back to the cycle's first ledger entry, so a
    cycle's charts are not cut off at the last N months."""
    first = (await db.execute(
        select(func.min(FinanceTransaction.transaction_date))
        .where(FinanceTransaction.organization_id == org_id, cyc_resolve.ledger_cond(cycle)))).scalar_one_or_none()
    if first is None:
        return months
    span = (today.year - first.year) * 12 + (today.month - first.month) + 1
    return max(months, min(span, 24))


async def analytics_report(db: AsyncSession, org_id: uuid.UUID, months: int, cycle: CycleSel | None = None,
                           fit_cycle: bool = False) -> s.AnalyticsReport:
    tz, today = await resolve_timezone(db, org_id)
    if fit_cycle and cycle is not None:
        months = await _months_covering_cycle(db, org_id, months, cycle, today)
    keys = month_keys(today, months)
    start = month_start(keys[0])
    return s.AnalyticsReport(
        start_date=start, end_date=today, months=months, timezone=tz,
        finance=await _finance(db, org_id, keys, start, today, cycle),
        sales=await _sales(db, org_id, tz, keys, start, today, cycle),
        herd=await _herd(db, org_id, cycle),
        dairy=await _dairy(db, org_id, today),
        crops=await _crops(db, org_id, tz, keys, start, today, cycle),
        inventory=await _inventory(db, org_id),
        health=await _health(db, org_id, tz, keys, start, today),
    )