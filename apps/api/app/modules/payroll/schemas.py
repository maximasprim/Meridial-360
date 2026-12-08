import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

KIND_PATTERN = "^(earning|reimbursement|deduction)$"


def _clean(v):
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


class PayeBand(BaseModel):
    up_to: Decimal | None = Field(default=None, gt=0)       # monthly pay up to this amount; empty for the top band
    rate: Decimal = Field(ge=0, le=100)                     # percent


class SettingsIn(BaseModel):
    paye_bands: list[PayeBand] = Field(min_length=1, max_length=12)
    personal_relief: Decimal = Field(ge=0, le=1_000_000)
    nssf_rate: Decimal = Field(ge=0, le=100)
    nssf_upper_limit: Decimal = Field(ge=0, le=100_000_000)
    shif_rate: Decimal = Field(ge=0, le=100)
    shif_minimum: Decimal = Field(ge=0, le=1_000_000)
    housing_levy_rate: Decimal = Field(ge=0, le=100)
    housing_levy_employer_rate: Decimal = Field(ge=0, le=100)
    nita_levy: Decimal = Field(ge=0, le=1_000_000)
    unpaid_leave_divisor: int = Field(ge=1, le=31)


class SettingsOut(SettingsIn):
    model_config = ConfigDict(from_attributes=True)
    updated_at: datetime | None = None
    is_default: bool = False         # still the starting figures nobody has reviewed


class PayItemCreate(BaseModel):
    employee_id: uuid.UUID
    kind: str = Field(pattern=KIND_PATTERN)
    label: str = Field(min_length=1, max_length=128)
    amount: Decimal = Field(gt=0, le=100_000_000)
    start_date: date | None = None
    end_date: date | None = None


class PayItemUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=128)
    amount: Decimal | None = Field(default=None, gt=0, le=100_000_000)
    is_active: bool | None = None
    start_date: date | None = None
    end_date: date | None = None


class PayItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    employee_id: uuid.UUID
    kind: str
    label: str
    amount: Decimal
    is_active: bool
    start_date: date | None
    end_date: date | None


class RunCreate(BaseModel):
    year: int = Field(ge=2000, le=2100)
    month: int = Field(ge=1, le=12)
    notes: str | None = Field(default=None, max_length=255)

    @field_validator("notes", mode="before")
    @classmethod
    def _c(cls, v):
        return _clean(v)


class AdjustmentCreate(BaseModel):
    kind: str = Field(pattern=KIND_PATTERN)
    label: str = Field(min_length=1, max_length=128)
    amount: Decimal = Field(gt=0, le=100_000_000)


class AdjustmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    label: str
    amount: Decimal
    source: str


class PayslipSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    employee_id: uuid.UUID
    employee_number: str
    employee_name: str
    job_title: str | None
    pay_frequency: str
    days_paid: Decimal | None
    gross_pay: Decimal
    paye: Decimal
    nssf_employee: Decimal
    shif: Decimal
    housing_levy_employee: Decimal
    other_deductions: Decimal
    total_deductions: Decimal
    net_pay: Decimal
    employer_cost: Decimal
    warnings: str | None


class PayslipOut(PayslipSummary):
    run_id: uuid.UUID
    period_year: int | None = None
    period_month: int | None = None
    run_status: str | None = None
    payment_method: str | None
    payment_destination: str | None
    basic_rate: Decimal
    unpaid_leave_days: Decimal
    basic_earned: Decimal
    other_earnings: Decimal
    reimbursements: Decimal
    nssf_employer: Decimal
    housing_levy_employer: Decimal
    nita_levy: Decimal
    taxable_pay: Decimal
    adjustments: list[AdjustmentOut] = []


class SkippedEmployee(BaseModel):
    employee_id: uuid.UUID
    employee_name: str
    reason: str


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    period_year: int
    period_month: int
    status: str
    notes: str | None
    employee_count: int
    total_gross: Decimal
    total_statutory: Decimal
    total_other_deductions: Decimal
    total_reimbursements: Decimal
    total_net: Decimal
    total_employer_contributions: Decimal
    total_employer_cost: Decimal
    approved_at: datetime | None
    paid_at: datetime | None
    created_at: datetime


class RunDetail(RunOut):
    payslips: list[PayslipSummary] = []
    skipped: list[SkippedEmployee] = []        # people left out of a new run, and why
