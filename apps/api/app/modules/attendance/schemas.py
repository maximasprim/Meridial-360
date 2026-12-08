import uuid
from datetime import date, time
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

STATUS_PATTERN = "^(present|late|half_day|absent|off)$"


class AttendanceIn(BaseModel):
    status: str = Field(pattern=STATUS_PATTERN)
    clock_in: time | None = None
    clock_out: time | None = None
    notes: str | None = Field(default=None, max_length=255)

    @field_validator("notes", mode="before")
    @classmethod
    def _clean(cls, v):
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v

    @model_validator(mode="after")
    def _times_make_sense(self) -> "AttendanceIn":
        if self.clock_in and self.clock_out and self.clock_out <= self.clock_in:
            raise ValueError("The time they left must be after the time they arrived")
        if self.status in ("absent", "off") and (self.clock_in or self.clock_out):
            raise ValueError("Someone marked absent or off has no clock times")
        return self


class BulkRow(AttendanceIn):
    employee_id: uuid.UUID


class BulkIn(BaseModel):
    work_date: date
    rows: list[BulkRow] = Field(min_length=1, max_length=500)


class AttendanceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    employee_id: uuid.UUID
    work_date: date
    status: str
    clock_in: time | None
    clock_out: time | None
    notes: str | None
    hours_worked: Decimal | None = None


class RosterRow(BaseModel):
    employee_id: uuid.UUID
    employee_name: str
    employee_number: str
    job_title: str | None
    department: str | None
    shift_start: time | None = None          # from the work schedule, when there is one for that day
    shift_end: time | None = None
    on_leave: str | None = None              # the leave type, when approved leave covers the day
    record: AttendanceOut | None = None


class Roster(BaseModel):
    work_date: date
    is_rest_day: bool                        # a Sunday or a public holiday
    holiday_name: str | None = None
    rows: list[RosterRow]


class SummaryRow(BaseModel):
    employee_id: uuid.UUID
    employee_name: str
    employee_number: str
    present: Decimal
    late: Decimal
    half_day: Decimal
    absent: Decimal
    leave_days: Decimal
    hours: Decimal
