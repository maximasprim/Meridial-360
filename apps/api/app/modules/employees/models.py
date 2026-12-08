import uuid
from datetime import date, datetime, time

from sqlalchemy import Boolean, LargeBinary, String, Text, Date, DateTime, Numeric, Time, ForeignKey, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, UUIDPKMixin, TimestampMixin

# Spec §27: "employment status" - active while working, on_leave for a
# temporary absence, suspended pending a disciplinary/administrative matter,
# terminated as the only terminal state. Deliberately not modelling payroll/
# attendance/leave-request detail here - spec §27 explicitly lists those as
# "potential future modules" to design *for*, not build now.
EMPLOYMENT_STATUSES = ("active", "on_leave", "suspended", "terminated")

# Bio-data vocabularies (the API validates against these; the database repeats them as CHECK constraints, migration 0061).
GENDERS = ("male", "female", "other")
MARITAL_STATUSES = ("single", "married", "divorced", "widowed")
PAY_FREQUENCIES = ("daily", "weekly", "monthly")
PAYMENT_METHODS = ("cash", "bank", "mobile_money")
CONTACT_TYPES = ("next_of_kin", "emergency_contact", "dependant")
DOCUMENT_TYPES = ("national_id", "passport", "contract", "cv", "certificate", "driving_licence", "work_permit", "medical", "tax", "other")

_STATUS_TRANSITIONS: dict[str, set[str]] = {
    "active": {"on_leave", "suspended", "terminated"},
    "on_leave": {"active", "terminated"},
    "suspended": {"active", "terminated"},
    "terminated": set(),
}


class Employee(Base, UUIDPKMixin, TimestampMixin):
    """Spec §27 employee profile.

    Deliberately a separate table from `identity.User`, linked by an optional
    `user_id`: every *system user* who is farm staff (e.g. a Farm Worker
    logging in to record weights) can have a matching Employee HR profile,
    but not every Employee needs system access (e.g. a casual laborer who
    never logs in). `user_id` is how the two are reconciled without forcing
    one model to do both jobs.
    """
    __tablename__ = "employees"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    employee_number: Mapped[str] = mapped_column(String(32), index=True)
    full_name: Mapped[str] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    department: Mapped[str | None] = mapped_column(String(128), nullable=True)  # e.g. livestock, dairy, sales
    job_title: Mapped[str | None] = mapped_column(String(128), nullable=True)
    employment_type: Mapped[str] = mapped_column(String(32), default="full_time")  # full_time|part_time|casual|contract
    employment_status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    assigned_farm_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("farms.id"), nullable=True)
    assigned_location_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("locations.id"), nullable=True
    )
    hire_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    termination_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # ---- Bio-data (migration 0061). All optional: a casual labourer can be added with just a name and filled in later.
    date_of_birth: Mapped[date | None] = mapped_column(Date, nullable=True)
    gender: Mapped[str | None] = mapped_column(String(16), nullable=True)
    marital_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    nationality: Mapped[str | None] = mapped_column(String(64), nullable=True)
    blood_group: Mapped[str | None] = mapped_column(String(8), nullable=True)
    education_level: Mapped[str | None] = mapped_column(String(64), nullable=True)
    skills: Mapped[str | None] = mapped_column(Text, nullable=True)
    # identification and statutory numbers
    national_id_number: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    passport_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    tax_pin: Mapped[str | None] = mapped_column(String(32), nullable=True)                    # KRA PIN in Kenya
    social_security_number: Mapped[str | None] = mapped_column(String(32), nullable=True)     # NSSF in Kenya
    health_insurance_number: Mapped[str | None] = mapped_column(String(32), nullable=True)    # SHA / NHIF in Kenya
    # contact and address (phone and email are above)
    alternative_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    residential_address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    postal_address: Mapped[str | None] = mapped_column(String(128), nullable=True)
    county: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # employment extras
    probation_end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    contract_end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    reports_to_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"), nullable=True)
    # pay and how the person is paid. Reference details only: payroll itself is still a future module.
    basic_pay: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)
    pay_frequency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    payment_method: Mapped[str | None] = mapped_column(String(16), nullable=True)
    bank_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    bank_branch: Mapped[str | None] = mapped_column(String(128), nullable=True)
    bank_account_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    bank_account_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mobile_money_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Whether NSSF, SHIF, the housing levy and PAYE apply when this person is paid (migration 0063). On for everyone unless turned off.
    statutory_deductions: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # Photo (migration 0063): the processed JPEG and a small thumbnail are kept in the database and only ever served to a
    # signed-in user with employees.manage - never from a public bucket. `deferred` so ordinary queries do not load them.
    photo_content_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    photo_data: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True, nullable=True)
    photo_thumb: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True, nullable=True)
    photo_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def has_photo(self) -> bool:
        return self.photo_content_type is not None

    shifts: Mapped[list["WorkShift"]] = relationship(back_populates="employee", cascade="all, delete-orphan")


class EmployeeContact(Base, UUIDPKMixin, TimestampMixin):
    """A person connected to an employee: next of kin, an emergency contact, or a dependant (for medical cover and the
    like). An employee can have several of each; one per type is marked primary."""
    __tablename__ = "employee_contacts"

    employee_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"), index=True)
    contact_type: Mapped[str] = mapped_column(String(24), default="next_of_kin")
    full_name: Mapped[str] = mapped_column(String(255))
    relationship_to_employee: Mapped[str | None] = mapped_column("relationship", String(64), nullable=True)   # spouse, parent, brother...
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    alternative_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    national_id_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    date_of_birth: Mapped[date | None] = mapped_column(Date, nullable=True)       # mainly for dependants
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)


class EmployeeDocument(Base, UUIDPKMixin, TimestampMixin):
    """A register of an employee's documents (contract, ID, certificates, licences, permits) with their numbers and
    expiry dates, so renewals are not missed. It records the document; the scanned file itself is not stored here."""
    __tablename__ = "employee_documents"

    employee_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"), index=True)
    document_type: Mapped[str] = mapped_column(String(24), default="other")
    title: Mapped[str] = mapped_column(String(255))
    document_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    issue_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # The scanned file (migration 0063): PDF, JPEG, PNG or WebP up to 5 MB, kept in the database and served only to a
    # signed-in user with employees.manage.
    file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    file_content_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    file_data: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True, nullable=True)
    file_uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def has_file(self) -> bool:
        return self.file_content_type is not None


class EmployeeStatusEvent(Base, UUIDPKMixin):
    """Append-only employment-status history - same rationale/mechanism as
    every other status trail in this codebase (spec §28: important actions,
    here specifically "role/employment changed", must be auditable)."""
    __tablename__ = "employee_status_events"

    employee_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"), index=True)
    from_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    to_status: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    changed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class WorkShift(Base, UUIDPKMixin, TimestampMixin):
    """Spec §27 "work schedules" - a lightweight rota entry, not a full
    scheduling/attendance system (that stays future scope, per spec's own
    phrasing). Records who is expected where, when; does not track actual
    clock-in/clock-out (that's attendance, explicitly deferred)."""
    __tablename__ = "work_shifts"

    employee_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"), index=True)
    shift_date: Mapped[date] = mapped_column(Date, index=True)
    start_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    end_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    location_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("locations.id"), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)

    employee: Mapped["Employee"] = relationship(back_populates="shifts")


class EmployeeCounter(Base):
    """Per-org gap-free employee numbering under a row lock - same pattern as
    finance.InvoiceCounter / procurement.PurchaseOrderCounter."""
    __tablename__ = "employee_counters"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    next_number: Mapped[int] = mapped_column(Integer, default=1)
