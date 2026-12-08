import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin, UUIDPKMixin

RUN_STATUSES = ("draft", "approved", "paid")
ITEM_KINDS = ("earning", "reimbursement", "deduction")     # taxable pay | paid back to the employee, not taxed | taken off net pay


class PayrollSettings(Base, TimestampMixin):
    """The statutory rates an organisation's payroll uses. One row per organisation, created from calc.DEFAULT_SETTINGS the
    first time payroll is opened, and editable because the law changes. Have an accountant confirm them."""
    __tablename__ = "payroll_settings"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    paye_bands: Mapped[list] = mapped_column(JSONB)                                  # [{"up_to": 24000, "rate": 10}, ... {"up_to": null, "rate": 35}]
    personal_relief: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    nssf_rate: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    nssf_upper_limit: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    shif_rate: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    shif_minimum: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    housing_levy_rate: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    housing_levy_employer_rate: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    nita_levy: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    unpaid_leave_divisor: Mapped[int] = mapped_column(Integer, default=26)


class EmployeePayItem(Base, UUIDPKMixin, TimestampMixin):
    """A recurring allowance or deduction (housing allowance, SACCO, loan repayment). Added to every payslip it covers."""
    __tablename__ = "employee_pay_items"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    employee_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    label: Mapped[str] = mapped_column(String(128))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)


class PayrollRun(Base, UUIDPKMixin, TimestampMixin):
    """One month's payroll for the organisation: draft (can be changed) -> approved (locked) -> paid (posted to Finance)."""
    __tablename__ = "payroll_runs"
    __table_args__ = (UniqueConstraint("organization_id", "period_year", "period_month", name="uq_payroll_runs_period"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    period_year: Mapped[int] = mapped_column(Integer)
    period_month: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="draft", index=True)
    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)
    employee_count: Mapped[int] = mapped_column(Integer, default=0)
    total_gross: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    total_statutory: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)          # what the employees pay: NSSF, SHIF, housing levy, PAYE
    total_other_deductions: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    total_reimbursements: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    total_net: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    total_employer_contributions: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)   # employer NSSF + housing levy + NITA
    total_employer_cost: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)            # gross + reimbursements + employer contributions
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finance_transaction_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)


class Payslip(Base, UUIDPKMixin, TimestampMixin):
    """One employee's pay for a run. The figures are stored (not recalculated on read) so an approved payslip never changes."""
    __tablename__ = "payslips"
    __table_args__ = (UniqueConstraint("run_id", "employee_id", name="uq_payslips_run_employee"),)

    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("payroll_runs.id"), index=True)
    employee_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"), index=True)
    employee_number: Mapped[str] = mapped_column(String(32))
    employee_name: Mapped[str] = mapped_column(String(255))
    job_title: Mapped[str | None] = mapped_column(String(128), nullable=True)
    pay_frequency: Mapped[str] = mapped_column(String(16), default="monthly")
    payment_method: Mapped[str | None] = mapped_column(String(16), nullable=True)
    payment_destination: Mapped[str | None] = mapped_column(String(255), nullable=True)   # "KCB 1234567" / "M-Pesa 0712..."
    basic_rate: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    days_paid: Mapped[Decimal | None] = mapped_column(Numeric(5, 1), nullable=True)       # daily-rate staff only
    unpaid_leave_days: Mapped[Decimal] = mapped_column(Numeric(5, 1), default=0)
    basic_earned: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    other_earnings: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    reimbursements: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    gross_pay: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    nssf_employee: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    nssf_employer: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    shif: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    housing_levy_employee: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    housing_levy_employer: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    nita_levy: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    taxable_pay: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    paye: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    other_deductions: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    total_deductions: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    net_pay: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    employer_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    warnings: Mapped[str | None] = mapped_column(String(500), nullable=True)


class PayslipAdjustment(Base, UUIDPKMixin, TimestampMixin):
    """A line on a payslip beyond the basic: an allowance, a reimbursement or a deduction. `recurring` lines come from the
    employee's pay items and are rebuilt on recalculation; `manual` lines were typed in for this run and are kept."""
    __tablename__ = "payslip_adjustments"

    payslip_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("payslips.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    label: Mapped[str] = mapped_column(String(128))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    source: Mapped[str] = mapped_column(String(10), default="manual")
