"""Kenyan payroll arithmetic (pure functions, no database). The reference case is the published worked example for KES 100,000."""
from decimal import Decimal as D

import pytest

from app.modules.payroll import calc

RATES = calc.Rates.from_settings(calc.DEFAULT_SETTINGS)


def test_reference_case_100k():
    s = calc.statutory(D(100000), RATES)
    assert (s["nssf_employee"], s["shif"], s["housing_employee"]) == (D("6000.00"), D("2750.00"), D("1500.00"))
    assert s["taxable_pay"] == D("89750.00")              # NSSF, SHIF and the housing levy come off before PAYE
    assert s["paye"] == D("19308.35")                     # 21,708.35 of tax less the 2,400 personal relief
    assert D(100000) - s["nssf_employee"] - s["shif"] - s["housing_employee"] - s["paye"] == D("70441.65")


def test_employer_side():
    s = calc.statutory(D(100000), RATES)
    assert (s["nssf_employer"], s["housing_employer"], s["nita"]) == (D("6000.00"), D("1500.00"), D("50.00"))


def test_nssf_is_capped_at_the_upper_earnings_limit():
    assert calc.nssf(D(108000), RATES) == D("6480.00") and calc.nssf(D(500000), RATES) == D("6480.00")
    assert calc.nssf(D(9000), RATES) == D("540.00")


def test_shif_has_a_minimum():
    assert calc.shif(D(5000), RATES) == D("300.00") and calc.shif(D(100000), RATES) == D("2750.00")


def test_low_pay_pays_no_paye_because_relief_covers_it():
    s = calc.statutory(D(20000), RATES)
    assert s["paye"] == D("0.00") and s["taxable_pay"] == D("17950.00")


def test_every_band_is_used_at_high_pay():
    assert calc.paye(D(24000), RATES) == D("0.00")                                        # 2,400 tax less 2,400 relief
    assert calc.paye(D(32333), RATES) == D("2083.25")                                     # 2,400 + 2,083.25 - 2,400
    assert calc.paye(D(500000), RATES) == D("2400") + D("2083.25") + D("0.30") * D(467667) - D(2400)
    # all five bands: 2,400 + 2,083.25 + 140,300.10 + 97,500 + 70,000 = 312,283.35, less the 2,400 relief
    assert calc.paye(D(1000000), RATES) == D("309883.35")
    assert calc.statutory(D(1000000), RATES)["paye"] == D("292740.35")                  # after NSSF, SHIF and the levy come off first


def test_no_pay_no_deductions():
    s = calc.statutory(D(0), RATES)
    assert all(v == 0 for v in s.values())


def test_switching_statutory_deductions_off():
    s = calc.statutory(D(50000), RATES, apply=False)
    assert s["paye"] == 0 and s["nssf_employee"] == 0 and s["shif"] == 0 and s["housing_employee"] == 0 and s["nita"] == 0


def test_rates_can_be_changed():
    """A change in the law is a settings edit: here the relief doubles and the first band stretches to 30,000."""
    settings = {**calc.DEFAULT_SETTINGS, "personal_relief": 4800, "paye_bands": [{"up_to": 30000, "rate": 10}, {"up_to": None, "rate": 30}]}
    r = calc.Rates.from_settings(settings)
    assert calc.paye(D(40000), r) == D("3000") + D("3000") - D("4800")


@pytest.mark.parametrize("bands", [
    [], [{"up_to": 10, "rate": 5}], [{"up_to": None, "rate": 10}, {"up_to": None, "rate": 20}],
    [{"up_to": 100, "rate": 10}, {"up_to": 50, "rate": 20}, {"up_to": None, "rate": 30}], [{"up_to": None, "rate": 120}],
])
def test_bad_bands_are_refused(bands):
    with pytest.raises(ValueError):
        calc.validate_bands(bands)


def test_default_bands_are_valid():
    calc.validate_bands(calc.DEFAULT_PAYE_BANDS)
