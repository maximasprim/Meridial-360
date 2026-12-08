import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

APPLIES_TO_PATTERN = "^(all|female|male)$"


def _blank_to_none(v):
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


class LeaveTypeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    days_per_year: Decimal | None = Field(default=None, ge=0, le=366)
    is_paid: bool = True
    applies_to: str = Field(default="all", pattern=APPLIES_TO_PATTERN)


class LeaveTypeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    days_per_year: Decimal | None = Field(default=None, ge=0, le=366)
    is_paid: bool | None = None
    applies_to: str | None = Field(default=None, pattern=APPLIES_TO_PATTERN)
    is_active: bool | None = None


class LeaveTypeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    days_per_year: Decimal | None
    is_paid: bool
    applies_to: str
    is_active: bool
    sort_order: int


class LeaveRequestCreate(BaseModel):
    employee_id: uuid.UUID
    leave_type_id: uuid.UUID
    start_date: date
    end_date: date
    days: Decimal | None = Field(default=None, gt=0, le=366)      # leave empty to count the working days; set it for a half day
    reason: str | None = Field(default=None, max_length=255)
    approve_now: bool = False                                    # HR recording leave that is already agreed

    @field_validator("reason", mode="before")
    @classmethod
    def _clean(cls, v):
        return _blank_to_none(v)

    @model_validator(mode="after")
    def _dates_in_order(self) -> "LeaveRequestCreate":
        if self.end_date < self.start_date:
            raise ValueError("The last day of leave cannot be before the first")
        if (self.end_date - self.start_date).days > 366:
            raise ValueError("A single leave request cannot be longer than a year")
        if self.days is not None and (self.days * 2) % 1 != 0:
            raise ValueError("Days must be whole or half days")
        return self


class ReviewIn(BaseModel):
    note: str | None = Field(default=None, max_length=255)

    @field_validator("note", mode="before")
    @classmethod
    def _clean(cls, v):
        return _blank_to_none(v)


class LeaveRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    employee_id: uuid.UUID
    employee_name: str | None = None
    employee_number: str | None = None
    leave_type_id: uuid.UUID
    leave_type_name: str | None = None
    is_paid: bool = True
    start_date: date
    end_date: date
    days: Decimal
    status: str
    reason: str | None
    review_note: str | None
    reviewed_at: datetime | None
    created_at: datetime


class AdjustmentCreate(BaseModel):
    employee_id: uuid.UUID
    leave_type_id: uuid.UUID
    year: int = Field(ge=2000, le=2100)
    days: Decimal = Field(ge=-366, le=366)
    reason: str = Field(min_length=1, max_length=255)

    @model_validator(mode="after")
    def _not_zero(self) -> "AdjustmentCreate":
        if self.days == 0 or (self.days * 2) % 1 != 0:
            raise ValueError("Enter a whole or half number of days, not zero")
        return self


class AdjustmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    employee_id: uuid.UUID
    leave_type_id: uuid.UUID
    year: int
    days: Decimal
    reason: str
    created_at: datetime


class BalanceLine(BaseModel):
    leave_type_id: uuid.UUID
    leave_type_name: str
    entitlement: Decimal
    adjustments: Decimal
    taken: Decimal
    pending: Decimal
    remaining: Decimal


class EmployeeBalances(BaseModel):
    employee_id: uuid.UUID
    employee_name: str
    employee_number: str
    lines: list[BalanceLine]


class HolidayCreate(BaseModel):
    holiday_date: date
    name: str = Field(min_length=1, max_length=128)


class HolidayOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    holiday_date: date
    name: str
