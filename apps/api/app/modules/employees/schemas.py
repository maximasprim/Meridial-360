import uuid
from datetime import date, datetime, time
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

EMPLOYMENT_STATUS_PATTERN = "^(active|on_leave|suspended|terminated)$"
EMPLOYMENT_TYPE_PATTERN = "^(full_time|part_time|casual|contract)$"
GENDER_PATTERN = "^(male|female|other)$"
MARITAL_STATUS_PATTERN = "^(single|married|divorced|widowed)$"
PAY_FREQUENCY_PATTERN = "^(daily|weekly|monthly)$"
PAYMENT_METHOD_PATTERN = "^(cash|bank|mobile_money)$"
CONTACT_TYPE_PATTERN = "^(next_of_kin|emergency_contact|dependant)$"
DOCUMENT_TYPE_PATTERN = "^(national_id|passport|contract|cv|certificate|driving_licence|work_permit|medical|tax|other)$"


def _blank_to_none(value):
    """Forms send "" for an empty box; store nothing rather than an empty string."""
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


class EmployeeProfileFields(BaseModel):
    """Bio-data an employee record can hold, all optional. Shared by create, update and the detail view."""
    date_of_birth: date | None = None
    gender: str | None = Field(default=None, pattern=GENDER_PATTERN)
    marital_status: str | None = Field(default=None, pattern=MARITAL_STATUS_PATTERN)
    nationality: str | None = Field(default=None, max_length=64)
    blood_group: str | None = Field(default=None, max_length=8)
    education_level: str | None = Field(default=None, max_length=64)
    skills: str | None = None
    national_id_number: str | None = Field(default=None, max_length=32)
    passport_number: str | None = Field(default=None, max_length=32)
    tax_pin: str | None = Field(default=None, max_length=32)
    social_security_number: str | None = Field(default=None, max_length=32)
    health_insurance_number: str | None = Field(default=None, max_length=32)
    alternative_phone: str | None = Field(default=None, max_length=32)
    residential_address: str | None = Field(default=None, max_length=255)
    postal_address: str | None = Field(default=None, max_length=128)
    county: str | None = Field(default=None, max_length=64)
    probation_end_date: date | None = None
    contract_end_date: date | None = None
    reports_to_id: uuid.UUID | None = None
    basic_pay: Decimal | None = Field(default=None, ge=0)
    pay_frequency: str | None = Field(default=None, pattern=PAY_FREQUENCY_PATTERN)
    payment_method: str | None = Field(default=None, pattern=PAYMENT_METHOD_PATTERN)
    bank_name: str | None = Field(default=None, max_length=128)
    bank_branch: str | None = Field(default=None, max_length=128)
    bank_account_name: str | None = Field(default=None, max_length=255)
    bank_account_number: str | None = Field(default=None, max_length=64)
    mobile_money_number: str | None = Field(default=None, max_length=32)
    statutory_deductions: bool = True        # off for someone NSSF / SHIF / housing levy / PAYE do not apply to

    @field_validator(
        "gender", "marital_status", "nationality", "blood_group", "education_level", "skills", "national_id_number", "passport_number",
        "tax_pin", "social_security_number", "health_insurance_number", "alternative_phone", "residential_address", "postal_address",
        "county", "pay_frequency", "payment_method", "bank_name", "bank_branch", "bank_account_name", "bank_account_number",
        "mobile_money_number", mode="before",
    )
    @classmethod
    def _clean_text(cls, v):
        return _blank_to_none(v)

    @field_validator("tax_pin", mode="after")
    @classmethod
    def _tax_pin_upper(cls, v):
        return v.upper() if v else v

    @field_validator("date_of_birth", mode="after")
    @classmethod
    def _born_in_the_past(cls, v):
        if v is not None and not (date(1900, 1, 1) <= v <= date.today()):
            raise ValueError("Enter a real date of birth")
        return v


class EmployeeCreate(EmployeeProfileFields):
    user_id: uuid.UUID | None = None
    full_name: str = Field(min_length=1, max_length=255)
    phone: str | None = None
    email: EmailStr | None = None
    department: str | None = None
    job_title: str | None = None
    employment_type: str = Field(default="full_time", pattern=EMPLOYMENT_TYPE_PATTERN)
    assigned_farm_id: uuid.UUID | None = None
    assigned_location_id: uuid.UUID | None = None
    hire_date: date | None = None
    notes: str | None = None


class EmployeeUpdate(EmployeeProfileFields):
    user_id: uuid.UUID | None = None  # link / unlink the login account; omit to leave it as it is, null to unlink
    full_name: str | None = None
    phone: str | None = None
    email: EmailStr | None = None
    department: str | None = None
    job_title: str | None = None
    hire_date: date | None = None
    employment_type: str | None = Field(default=None, pattern=EMPLOYMENT_TYPE_PATTERN)
    assigned_farm_id: uuid.UUID | None = None
    assigned_location_id: uuid.UUID | None = None
    notes: str | None = None


class EmployeeStatusUpdate(BaseModel):
    status: str = Field(pattern=EMPLOYMENT_STATUS_PATTERN)
    reason: str | None = None
    effective_date: date | None = None  # used only for status == terminated -> termination_date


class EmployeeStatusEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    from_status: str | None
    to_status: str
    reason: str | None
    changed_by: uuid.UUID | None
    changed_at: datetime


class EmployeeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    organization_id: uuid.UUID
    user_id: uuid.UUID | None
    employee_number: str
    full_name: str
    phone: str | None
    email: str | None
    department: str | None
    job_title: str | None
    employment_type: str
    employment_status: str
    assigned_farm_id: uuid.UUID | None
    assigned_location_id: uuid.UUID | None
    hire_date: date | None
    termination_date: date | None
    notes: str | None
    created_at: datetime
    has_photo: bool = False
    photo_updated_at: datetime | None = None      # changes whenever the photo does, so a screen knows to reload it


class LoginAccountOut(BaseModel):
    """A staff login account, and the employee record (if any) it is linked to. Powers the 'Login account' picker."""
    id: uuid.UUID
    full_name: str
    email: str
    is_active: bool
    employee_id: uuid.UUID | None = None
    employee_number: str | None = None


class ContactCreate(BaseModel):
    contact_type: str = Field(default="next_of_kin", pattern=CONTACT_TYPE_PATTERN)
    full_name: str = Field(min_length=1, max_length=255)
    relationship: str | None = Field(default=None, max_length=64)
    phone: str | None = Field(default=None, max_length=32)
    alternative_phone: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    address: str | None = Field(default=None, max_length=255)
    national_id_number: str | None = Field(default=None, max_length=32)
    date_of_birth: date | None = None
    is_primary: bool | None = None          # unset: the first contact of a type becomes the primary one
    notes: str | None = Field(default=None, max_length=255)

    @field_validator("relationship", "phone", "alternative_phone", "email", "address", "national_id_number", "notes", mode="before")
    @classmethod
    def _clean_text(cls, v):
        return _blank_to_none(v)

    @model_validator(mode="after")
    def _a_way_to_reach_them(self) -> "ContactCreate":
        if self.contact_type != "dependant" and not (self.phone or self.alternative_phone):
            raise ValueError("A next of kin or emergency contact needs a phone number")
        return self


class ContactUpdate(BaseModel):
    contact_type: str | None = Field(default=None, pattern=CONTACT_TYPE_PATTERN)
    full_name: str | None = Field(default=None, min_length=1, max_length=255)
    relationship: str | None = Field(default=None, max_length=64)
    phone: str | None = Field(default=None, max_length=32)
    alternative_phone: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    address: str | None = Field(default=None, max_length=255)
    national_id_number: str | None = Field(default=None, max_length=32)
    date_of_birth: date | None = None
    is_primary: bool | None = None
    notes: str | None = Field(default=None, max_length=255)

    @field_validator("relationship", "phone", "alternative_phone", "email", "address", "national_id_number", "notes", mode="before")
    @classmethod
    def _clean_text(cls, v):
        return _blank_to_none(v)


class ContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    employee_id: uuid.UUID
    contact_type: str
    full_name: str
    relationship: str | None = Field(default=None, validation_alias="relationship_to_employee")
    phone: str | None
    alternative_phone: str | None
    email: str | None
    address: str | None
    national_id_number: str | None
    date_of_birth: date | None
    is_primary: bool
    notes: str | None


class DocumentCreate(BaseModel):
    document_type: str = Field(default="other", pattern=DOCUMENT_TYPE_PATTERN)
    title: str = Field(min_length=1, max_length=255)
    document_number: str | None = Field(default=None, max_length=64)
    issue_date: date | None = None
    expiry_date: date | None = None
    notes: str | None = Field(default=None, max_length=255)

    @field_validator("document_number", "notes", mode="before")
    @classmethod
    def _clean_text(cls, v):
        return _blank_to_none(v)

    @model_validator(mode="after")
    def _expiry_after_issue(self) -> "DocumentCreate":
        if self.issue_date and self.expiry_date and self.expiry_date < self.issue_date:
            raise ValueError("The expiry date cannot be before the issue date")
        return self


class DocumentUpdate(BaseModel):
    document_type: str | None = Field(default=None, pattern=DOCUMENT_TYPE_PATTERN)
    title: str | None = Field(default=None, min_length=1, max_length=255)
    document_number: str | None = Field(default=None, max_length=64)
    issue_date: date | None = None
    expiry_date: date | None = None
    notes: str | None = Field(default=None, max_length=255)

    @field_validator("document_number", "notes", mode="before")
    @classmethod
    def _clean_text(cls, v):
        return _blank_to_none(v)


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    employee_id: uuid.UUID
    document_type: str
    title: str
    document_number: str | None
    issue_date: date | None
    expiry_date: date | None
    notes: str | None
    has_file: bool = False
    file_name: str | None = None
    file_content_type: str | None = None
    file_size: int | None = None
    file_uploaded_at: datetime | None = None


class EmployeeDetailOut(EmployeeOut, EmployeeProfileFields):
    """The full record: everything in the list view, plus the bio-data, next of kin / contacts and documents."""
    model_config = ConfigDict(from_attributes=True)
    status_history: list[EmployeeStatusEventOut]
    contacts: list[ContactOut] = []
    documents: list[DocumentOut] = []
    reports_to_name: str | None = None
    profile_completeness: int = 0            # percent of the key details that are filled in
    profile_missing: list[str] = []          # what is still missing, in plain words


class WorkShiftCreate(BaseModel):
    shift_date: date
    start_time: time | None = None
    end_time: time | None = None
    location_id: uuid.UUID | None = None
    notes: str | None = None


class WorkShiftOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    employee_id: uuid.UUID
    shift_date: date
    start_time: time | None
    end_time: time | None
    location_id: uuid.UUID | None
    notes: str | None
