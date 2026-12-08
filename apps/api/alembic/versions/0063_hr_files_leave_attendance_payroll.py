"""Employee photo and document files, leave, attendance and payroll.

Revision ID: 0063
Revises: 0062

  * employees: photo (processed JPEG + thumbnail) and a statutory_deductions switch (on for everyone).
  * employee_documents: the scanned file (name, type, size, bytes) behind each document record.
  * leave_types, leave_requests, leave_adjustments, public_holidays.
  * attendance_records (one row per person per day).
  * payroll_settings, employee_pay_items, payroll_runs, payslips, payslip_adjustments.
  * three new permissions: payroll.manage (granted to the Farm Owner role only), leave.manage and attendance.manage
    (granted to every role that already holds employees.manage). The owner can change any role under Team > Roles.
Existing data is untouched. Downgrade drops the new tables and columns (leave, attendance, payroll and the files are lost).
"""
import uuid

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import postgresql as pg

revision = "0063"
down_revision = "0062"
branch_labels = None
depends_on = None

PERMISSIONS = (
    ("payroll.manage", "Run payroll, view payslips and set the statutory rates"),
    ("leave.manage", "Record, approve and reject leave; set leave types, balances and public holidays"),
    ("attendance.manage", "Record and view staff attendance"),
)

UUID = pg.UUID(as_uuid=True)
now_columns = lambda: (sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False))
org = lambda: sa.Column("organization_id", UUID, nullable=False, index=True)
money = lambda name, default=True: sa.Column(name, sa.Numeric(12, 2), nullable=False, server_default="0")


def _permission_id(bind, code: str, description: str) -> str:
    row = bind.execute(text("SELECT id FROM permissions WHERE code = :c"), {"c": code}).fetchone()
    if row is not None:
        return str(row[0])
    pid = str(uuid.uuid4())
    bind.execute(text("INSERT INTO permissions (id, code, description) VALUES (:i, :c, :d)"), {"i": pid, "c": code, "d": description})
    return pid


def upgrade() -> None:
    bind = op.get_bind()

    # ---- employees and their documents
    op.add_column("employees", sa.Column("statutory_deductions", sa.Boolean, nullable=False, server_default=sa.true()))
    op.add_column("employees", sa.Column("photo_content_type", sa.String(32), nullable=True))
    op.add_column("employees", sa.Column("photo_data", sa.LargeBinary, nullable=True))
    op.add_column("employees", sa.Column("photo_thumb", sa.LargeBinary, nullable=True))
    op.add_column("employees", sa.Column("photo_updated_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("employee_documents", sa.Column("file_name", sa.String(255), nullable=True))
    op.add_column("employee_documents", sa.Column("file_content_type", sa.String(64), nullable=True))
    op.add_column("employee_documents", sa.Column("file_size", sa.Integer, nullable=True))
    op.add_column("employee_documents", sa.Column("file_data", sa.LargeBinary, nullable=True))
    op.add_column("employee_documents", sa.Column("file_uploaded_at", sa.DateTime(timezone=True), nullable=True))

    # ---- leave
    op.create_table(
        "leave_types", sa.Column("id", UUID, primary_key=True), org(),
        sa.Column("name", sa.String(64), nullable=False), sa.Column("days_per_year", sa.Numeric(5, 1), nullable=True),
        sa.Column("is_paid", sa.Boolean, nullable=False, server_default=sa.true()), sa.Column("applies_to", sa.String(8), nullable=False, server_default="all"),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()), sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
        *now_columns(), sa.CheckConstraint("applies_to in ('all','female','male')", name="valid_leave_applies_to"))
    op.create_table(
        "leave_requests", sa.Column("id", UUID, primary_key=True), org(),
        sa.Column("employee_id", UUID, sa.ForeignKey("employees.id"), nullable=False, index=True),
        sa.Column("leave_type_id", UUID, sa.ForeignKey("leave_types.id"), nullable=False),
        sa.Column("start_date", sa.Date, nullable=False, index=True), sa.Column("end_date", sa.Date, nullable=False),
        sa.Column("days", sa.Numeric(5, 1), nullable=False), sa.Column("status", sa.String(12), nullable=False, server_default="pending", index=True),
        sa.Column("reason", sa.String(255), nullable=True), sa.Column("created_by", UUID, nullable=True), sa.Column("reviewed_by", UUID, nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True), sa.Column("review_note", sa.String(255), nullable=True),
        *now_columns(),
        sa.CheckConstraint("status in ('pending','approved','rejected','cancelled')", name="valid_leave_status"),
        sa.CheckConstraint("end_date >= start_date", name="valid_leave_dates"))
    op.create_table(
        "leave_adjustments", sa.Column("id", UUID, primary_key=True), org(),
        sa.Column("employee_id", UUID, sa.ForeignKey("employees.id"), nullable=False, index=True),
        sa.Column("leave_type_id", UUID, sa.ForeignKey("leave_types.id"), nullable=False),
        sa.Column("year", sa.Integer, nullable=False), sa.Column("days", sa.Numeric(5, 1), nullable=False),
        sa.Column("reason", sa.String(255), nullable=False), sa.Column("created_by", UUID, nullable=True), *now_columns())
    op.create_table(
        "public_holidays", sa.Column("id", UUID, primary_key=True), org(),
        sa.Column("holiday_date", sa.Date, nullable=False), sa.Column("name", sa.String(128), nullable=False), *now_columns(),
        sa.UniqueConstraint("organization_id", "holiday_date", name="uq_public_holidays_org_date"))

    # ---- attendance
    op.create_table(
        "attendance_records", sa.Column("id", UUID, primary_key=True), org(),
        sa.Column("employee_id", UUID, sa.ForeignKey("employees.id"), nullable=False, index=True),
        sa.Column("work_date", sa.Date, nullable=False, index=True), sa.Column("status", sa.String(10), nullable=False, server_default="present"),
        sa.Column("clock_in", sa.Time, nullable=True), sa.Column("clock_out", sa.Time, nullable=True), sa.Column("notes", sa.String(255), nullable=True),
        sa.Column("recorded_by", UUID, nullable=True), *now_columns(),
        sa.UniqueConstraint("employee_id", "work_date", name="uq_attendance_employee_day"),
        sa.CheckConstraint("status in ('present','late','half_day','absent','off')", name="valid_attendance_status"))

    # ---- payroll
    op.create_table(
        "payroll_settings", sa.Column("organization_id", UUID, primary_key=True), sa.Column("paye_bands", pg.JSONB, nullable=False),
        sa.Column("personal_relief", sa.Numeric(10, 2), nullable=False), sa.Column("nssf_rate", sa.Numeric(6, 3), nullable=False),
        sa.Column("nssf_upper_limit", sa.Numeric(12, 2), nullable=False), sa.Column("shif_rate", sa.Numeric(6, 3), nullable=False),
        sa.Column("shif_minimum", sa.Numeric(10, 2), nullable=False), sa.Column("housing_levy_rate", sa.Numeric(6, 3), nullable=False),
        sa.Column("housing_levy_employer_rate", sa.Numeric(6, 3), nullable=False), sa.Column("nita_levy", sa.Numeric(10, 2), nullable=False),
        sa.Column("unpaid_leave_divisor", sa.Integer, nullable=False, server_default="26"), *now_columns())
    op.create_table(
        "employee_pay_items", sa.Column("id", UUID, primary_key=True), org(),
        sa.Column("employee_id", UUID, sa.ForeignKey("employees.id"), nullable=False, index=True),
        sa.Column("kind", sa.String(16), nullable=False), sa.Column("label", sa.String(128), nullable=False), sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()), sa.Column("start_date", sa.Date, nullable=True), sa.Column("end_date", sa.Date, nullable=True),
        *now_columns(), sa.CheckConstraint("kind in ('earning','reimbursement','deduction')", name="valid_pay_item_kind"))
    op.create_table(
        "payroll_runs", sa.Column("id", UUID, primary_key=True), org(),
        sa.Column("period_year", sa.Integer, nullable=False), sa.Column("period_month", sa.Integer, nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="draft", index=True), sa.Column("notes", sa.String(255), nullable=True),
        sa.Column("employee_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("total_gross", sa.Numeric(14, 2), nullable=False, server_default="0"), sa.Column("total_statutory", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("total_other_deductions", sa.Numeric(14, 2), nullable=False, server_default="0"), sa.Column("total_reimbursements", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("total_net", sa.Numeric(14, 2), nullable=False, server_default="0"), sa.Column("total_employer_contributions", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("total_employer_cost", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("created_by", UUID, nullable=True), sa.Column("approved_by", UUID, nullable=True), sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True), sa.Column("finance_transaction_id", UUID, nullable=True), *now_columns(),
        sa.UniqueConstraint("organization_id", "period_year", "period_month", name="uq_payroll_runs_period"),
        sa.CheckConstraint("status in ('draft','approved','paid')", name="valid_payroll_status"),
        sa.CheckConstraint("period_month between 1 and 12", name="valid_payroll_month"))
    op.create_table(
        "payslips", sa.Column("id", UUID, primary_key=True),
        sa.Column("run_id", UUID, sa.ForeignKey("payroll_runs.id"), nullable=False, index=True),
        sa.Column("employee_id", UUID, sa.ForeignKey("employees.id"), nullable=False, index=True),
        sa.Column("employee_number", sa.String(32), nullable=False), sa.Column("employee_name", sa.String(255), nullable=False),
        sa.Column("job_title", sa.String(128), nullable=True), sa.Column("pay_frequency", sa.String(16), nullable=False, server_default="monthly"),
        sa.Column("payment_method", sa.String(16), nullable=True), sa.Column("payment_destination", sa.String(255), nullable=True),
        money("basic_rate"), sa.Column("days_paid", sa.Numeric(5, 1), nullable=True), sa.Column("unpaid_leave_days", sa.Numeric(5, 1), nullable=False, server_default="0"),
        money("basic_earned"), money("other_earnings"), money("reimbursements"), money("gross_pay"), money("nssf_employee"), money("nssf_employer"), money("shif"),
        money("housing_levy_employee"), money("housing_levy_employer"), money("nita_levy"), money("taxable_pay"), money("paye"), money("other_deductions"),
        money("total_deductions"), money("net_pay"), money("employer_cost"), sa.Column("warnings", sa.String(500), nullable=True), *now_columns(),
        sa.UniqueConstraint("run_id", "employee_id", name="uq_payslips_run_employee"))
    op.create_table(
        "payslip_adjustments", sa.Column("id", UUID, primary_key=True),
        sa.Column("payslip_id", UUID, sa.ForeignKey("payslips.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("kind", sa.String(16), nullable=False), sa.Column("label", sa.String(128), nullable=False), sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("source", sa.String(10), nullable=False, server_default="manual"), *now_columns(),
        sa.CheckConstraint("kind in ('earning','reimbursement','deduction')", name="valid_payslip_line_kind"))

    # ---- permissions: payroll to the Farm Owner role only; leave and attendance to every role that manages employees
    ids = {code: _permission_id(bind, code, desc) for code, desc in PERMISSIONS}
    bind.execute(text("INSERT INTO role_permissions (role_id, permission_id) SELECT r.id, CAST(:p AS uuid) FROM roles r WHERE r.is_system AND r.name = 'Farm Owner' "
                      "ON CONFLICT (role_id, permission_id) DO NOTHING"), {"p": ids["payroll.manage"]})
    for code in ("leave.manage", "attendance.manage"):
        bind.execute(text("INSERT INTO role_permissions (role_id, permission_id) SELECT DISTINCT rp.role_id, CAST(:p AS uuid) FROM role_permissions rp "
                          "JOIN permissions p ON p.id = rp.permission_id WHERE p.code = 'employees.manage' ON CONFLICT (role_id, permission_id) DO NOTHING"), {"p": ids[code]})


def downgrade() -> None:
    bind = op.get_bind()
    for code, _ in PERMISSIONS:
        bind.execute(text("DELETE FROM role_permissions WHERE permission_id IN (SELECT id FROM permissions WHERE code = :c)"), {"c": code})
        bind.execute(text("DELETE FROM permissions WHERE code = :c"), {"c": code})
    for table in ("payslip_adjustments", "payslips", "payroll_runs", "employee_pay_items", "payroll_settings", "attendance_records",
                  "public_holidays", "leave_adjustments", "leave_requests", "leave_types"):
        op.drop_table(table)
    for column in ("file_uploaded_at", "file_data", "file_size", "file_content_type", "file_name"):
        op.drop_column("employee_documents", column)
    for column in ("photo_updated_at", "photo_thumb", "photo_data", "photo_content_type", "statutory_deductions"):
        op.drop_column("employees", column)
