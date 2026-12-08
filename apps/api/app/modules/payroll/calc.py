"""Kenyan payroll arithmetic, as plain functions with no database or framework in them so it can be tested on its own.

Every rate is a parameter (see `Rates`, built from the organisation's payroll settings), never a constant buried in the
code, because the law changes. DEFAULT_RATES is the position at December 2026:

  * PAYE (monthly): 10% to 24,000; 25% to 32,333; 30% to 500,000; 32.5% to 800,000; 35% above. Personal relief 2,400.
    (Finance Act 2026 left the bands and relief alone. A Tax Laws (Amendment) Bill 2026 proposing a higher exempt
    threshold had been announced but not enacted when this was written - change the bands in Payroll > Settings if it passes.)
  * NSSF (Year 4, from February 2026): 6% of pay up to the upper earnings limit of 108,000, for employee and employer alike.
  * SHIF: 2.75% of gross pay, at least 300 a month (employee only).
  * Affordable Housing Levy: 1.5% of gross pay from the employee and 1.5% from the employer.
  * Since 27 December 2024 NSSF, SHIF and the employee's housing levy are deducted from pay BEFORE PAYE is worked out.
  * NITA levy: 50 a month per employee, paid by the employer.
Payroll is only as right as these settings: have your accountant confirm them before the first real run.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

D = Decimal
CENT = D("0.01")


def money(value) -> Decimal:
    return D(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


DEFAULT_PAYE_BANDS: list[dict] = [
    {"up_to": 24000, "rate": 10},
    {"up_to": 32333, "rate": 25},
    {"up_to": 500000, "rate": 30},
    {"up_to": 800000, "rate": 32.5},
    {"up_to": None, "rate": 35},          # no upper limit
]

DEFAULT_SETTINGS: dict = {
    "paye_bands": DEFAULT_PAYE_BANDS,
    "personal_relief": 2400,
    "nssf_rate": 6, "nssf_upper_limit": 108000,
    "shif_rate": 2.75, "shif_minimum": 300,
    "housing_levy_rate": 1.5, "housing_levy_employer_rate": 1.5,
    "nita_levy": 50,
    "unpaid_leave_divisor": 26,           # days a month's pay is divided by to value one unpaid day
}


@dataclass(frozen=True)
class Rates:
    paye_bands: tuple[tuple[Decimal | None, Decimal], ...]        # (upper limit or None, percent), lowest band first
    personal_relief: Decimal
    nssf_rate: Decimal
    nssf_upper_limit: Decimal
    shif_rate: Decimal
    shif_minimum: Decimal
    housing_rate: Decimal
    housing_employer_rate: Decimal
    nita_levy: Decimal

    @staticmethod
    def from_settings(s: dict) -> "Rates":
        bands = tuple((None if b.get("up_to") is None else D(str(b["up_to"])), D(str(b["rate"]))) for b in s["paye_bands"])
        return Rates(
            bands, D(str(s["personal_relief"])), D(str(s["nssf_rate"])), D(str(s["nssf_upper_limit"])),
            D(str(s["shif_rate"])), D(str(s["shif_minimum"])), D(str(s["housing_levy_rate"])),
            D(str(s["housing_levy_employer_rate"])), D(str(s["nita_levy"])),
        )


def validate_bands(bands: list[dict]) -> None:
    """Bands must climb: each limit above the one before, only the last may be open-ended, rates between 0 and 100."""
    if not bands:
        raise ValueError("Add at least one PAYE band")
    previous = D(0)
    for i, b in enumerate(bands):
        rate = D(str(b["rate"]))
        if not (D(0) <= rate <= D(100)):
            raise ValueError("A PAYE rate must be between 0 and 100")
        last = i == len(bands) - 1
        if b.get("up_to") is None:
            if not last:
                raise ValueError("Only the last PAYE band can have no upper limit")
        else:
            limit = D(str(b["up_to"]))
            if limit <= previous:
                raise ValueError("Each PAYE band must end above the one before it")
            previous = limit
    if bands[-1].get("up_to") is not None:
        raise ValueError("The last PAYE band must have no upper limit")


def paye(taxable_pay: Decimal, rates: Rates) -> Decimal:
    """Tax on a month's taxable pay: each slice taxed at its band's rate, then personal relief taken off (never below 0)."""
    if taxable_pay <= 0:
        return D("0.00")
    tax, lower = D(0), D(0)
    for upper, rate in rates.paye_bands:
        top = taxable_pay if upper is None else min(taxable_pay, upper)
        if top > lower:
            tax += (top - lower) * rate / 100
        if upper is None or taxable_pay <= upper:
            break
        lower = upper
    return money(max(D(0), tax - rates.personal_relief))


def nssf(gross: Decimal, rates: Rates) -> Decimal:
    """Employee (and, equally, employer) NSSF: the rate on pay up to the upper earnings limit."""
    if gross <= 0:
        return D("0.00")
    return money(min(gross, rates.nssf_upper_limit) * rates.nssf_rate / 100)


def shif(gross: Decimal, rates: Rates) -> Decimal:
    if gross <= 0:
        return D("0.00")
    return money(max(gross * rates.shif_rate / 100, rates.shif_minimum))


def housing_levy(gross: Decimal, rate: Decimal) -> Decimal:
    return money(gross * rate / 100) if gross > 0 else D("0.00")


def statutory(gross: Decimal, rates: Rates, apply: bool = True) -> dict[str, Decimal]:
    """Everything the law takes from (or adds to) one month's gross pay. With apply=False (someone not subject to
    statutory deductions) every figure is zero and the whole gross is taxable-free pay."""
    zero = D("0.00")
    if not apply or gross <= 0:
        return {"nssf_employee": zero, "nssf_employer": zero, "shif": zero, "housing_employee": zero, "housing_employer": zero,
                "nita": zero, "taxable_pay": money(gross) if gross > 0 else zero, "paye": zero}
    n = nssf(gross, rates)
    s = shif(gross, rates)
    h = housing_levy(gross, rates.housing_rate)
    taxable = max(zero, money(gross) - n - s - h)       # NSSF, SHIF and the housing levy come off before PAYE
    return {
        "nssf_employee": n, "nssf_employer": n, "shif": s,
        "housing_employee": h, "housing_employer": housing_levy(gross, rates.housing_employer_rate),
        "nita": money(rates.nita_levy), "taxable_pay": taxable, "paye": paye(taxable, rates),
    }
