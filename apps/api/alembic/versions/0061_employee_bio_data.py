"""Employee bio-data: personal, identification, contact, pay details, next of kin / contacts, and a document register.

Revision ID: 0061
Revises: 0060

  * employees: 26 new nullable columns (date of birth, gender, ID / tax / social security / health insurance numbers,
    address, pay and payment details, who they report to, contract and probation dates ...). Existing rows are untouched.
  * employee_contacts: next of kin, emergency contacts and dependants (several per employee, one primary per type).
  * employee_documents: contracts, IDs, certificates, licences and permits with their expiry dates.
Downgrade drops the two new tables and the new columns (the bio-data is lost).
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0061"
down_revision = "0060"
branch_labels = None
depends_on = None

NEW_EMPLOYEE_COLUMNS = (
    ("date_of_birth", sa.Date()), ("gender", sa.String(16)), ("marital_status", sa.String(16)), ("nationality", sa.String(64)),
    ("blood_group", sa.String(8)), ("education_level", sa.String(64)), ("skills", sa.Text()),
    ("national_id_number", sa.String(32)), ("passport_number", sa.String(32)), ("tax_pin", sa.String(32)),
    ("social_security_number", sa.String(32)), ("health_insurance_number", sa.String(32)),
    ("alternative_phone", sa.String(32)), ("residential_address", sa.String(255)), ("postal_address", sa.String(128)),
    ("county", sa.String(64)), ("probation_end_date", sa.Date()), ("contract_end_date", sa.Date()),
    ("basic_pay", sa.Numeric(12, 2)), ("pay_frequency", sa.String(16)), ("payment_method", sa.String(16)),
    ("bank_name", sa.String(128)), ("bank_branch", sa.String(128)), ("bank_account_name", sa.String(255)),
    ("bank_account_number", sa.String(64)), ("mobile_money_number", sa.String(32)),
)


def upgrade() -> None:
    for name, column_type in NEW_EMPLOYEE_COLUMNS:
        op.add_column("employees", sa.Column(name, column_type, nullable=True))
    op.add_column("employees", sa.Column("reports_to_id", pg.UUID(as_uuid=True), sa.ForeignKey("employees.id"), nullable=True))
    op.create_index("ix_employees_national_id_number", "employees", ["national_id_number"])
    op.create_check_constraint("valid_gender", "employees", "gender is null or gender in ('male','female','other')")
    op.create_check_constraint("valid_marital_status", "employees",
                               "marital_status is null or marital_status in ('single','married','divorced','widowed')")
    op.create_check_constraint("valid_pay_frequency", "employees", "pay_frequency is null or pay_frequency in ('daily','weekly','monthly')")
    op.create_check_constraint("valid_payment_method", "employees", "payment_method is null or payment_method in ('cash','bank','mobile_money')")

    op.create_table(
        "employee_contacts",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("employee_id", pg.UUID(as_uuid=True), sa.ForeignKey("employees.id"), nullable=False),
        sa.Column("contact_type", sa.String(24), nullable=False, server_default="next_of_kin"),
        sa.Column("full_name", sa.String(255), nullable=False),
        sa.Column("relationship", sa.String(64), nullable=True),
        sa.Column("phone", sa.String(32), nullable=True),
        sa.Column("alternative_phone", sa.String(32), nullable=True),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("address", sa.String(255), nullable=True),
        sa.Column("national_id_number", sa.String(32), nullable=True),
        sa.Column("date_of_birth", sa.Date, nullable=True),
        sa.Column("is_primary", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("notes", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("contact_type in ('next_of_kin','emergency_contact','dependant')", name="valid_contact_type"),
    )
    op.create_index("ix_employee_contacts_employee_id", "employee_contacts", ["employee_id"])

    op.create_table(
        "employee_documents",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("employee_id", pg.UUID(as_uuid=True), sa.ForeignKey("employees.id"), nullable=False),
        sa.Column("document_type", sa.String(24), nullable=False, server_default="other"),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("document_number", sa.String(64), nullable=True),
        sa.Column("issue_date", sa.Date, nullable=True),
        sa.Column("expiry_date", sa.Date, nullable=True),
        sa.Column("notes", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "document_type in ('national_id','passport','contract','cv','certificate','driving_licence','work_permit','medical','tax','other')",
            name="valid_document_type",
        ),
    )
    op.create_index("ix_employee_documents_employee_id", "employee_documents", ["employee_id"])
    op.create_index("ix_employee_documents_expiry_date", "employee_documents", ["expiry_date"])


def downgrade() -> None:
    op.drop_table("employee_documents")
    op.drop_table("employee_contacts")
    for name in ("valid_payment_method", "valid_pay_frequency", "valid_marital_status", "valid_gender"):
        op.drop_constraint(name, "employees", type_="check")
    op.drop_index("ix_employees_national_id_number", table_name="employees")
    op.drop_column("employees", "reports_to_id")
    for name, _type in reversed(NEW_EMPLOYEE_COLUMNS):
        op.drop_column("employees", name)
