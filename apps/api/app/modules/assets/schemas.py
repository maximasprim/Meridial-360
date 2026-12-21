import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.assets.taxonomy import ASSET_TYPE_PATTERN

ASSET_CONDITION_PATTERN = "^(excellent|good|fair|poor|out_of_service)$"
ASSET_STATUS_PATTERN = "^(in_use|in_storage|under_maintenance|for_sale|disposed)$"   # "reserved" is set by a shop order, never by hand
DISPOSAL_METHOD_PATTERN = "^(sold|scrapped|donated|lost)$"
MAINTENANCE_TYPE_PATTERN = "^(service|repair|inspection)$"


class AssetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    asset_type: str = Field(pattern=ASSET_TYPE_PATTERN)
    serial_number: str | None = None
    condition: str = Field(default="good", pattern=ASSET_CONDITION_PATTERN)
    acquisition_date: date | None = None
    acquisition_cost: Decimal | None = Field(default=None, ge=0)
    useful_life_years: int | None = Field(default=None, gt=0)
    salvage_value: Decimal | None = Field(default=None, ge=0)
    warranty_expiry: date | None = None
    assigned_farm_id: uuid.UUID | None = None
    assigned_location_id: uuid.UUID | None = None
    supplier_id: uuid.UUID | None = None
    notes: str | None = None
    # Tick to book the purchase cost to Finance as an expense now. Leave it off when the purchase is already in Finance
    # (for example it was bought on a purchase order) or is tracked elsewhere. It can be done later from the asset's page.
    record_in_finance: bool = False


class AssetUpdate(BaseModel):
    """Every detail of an asset can be corrected. Fields that are part of the books (cost, acquisition date, useful life,
    salvage value) are checked against Finance and disposal in service.update_asset before they are accepted."""
    asset_number: str | None = Field(default=None, min_length=1, max_length=32)
    name: str | None = Field(default=None, min_length=1, max_length=255)
    asset_type: str | None = Field(default=None, pattern=ASSET_TYPE_PATTERN)
    serial_number: str | None = None
    condition: str | None = Field(default=None, pattern=ASSET_CONDITION_PATTERN)
    status: str | None = Field(default=None, pattern=ASSET_STATUS_PATTERN)
    acquisition_date: date | None = None
    acquisition_cost: Decimal | None = Field(default=None, ge=0)
    useful_life_years: int | None = Field(default=None, gt=0)
    salvage_value: Decimal | None = Field(default=None, ge=0)
    warranty_expiry: date | None = None
    assigned_farm_id: uuid.UUID | None = None
    assigned_location_id: uuid.UUID | None = None
    supplier_id: uuid.UUID | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _required_fields_cannot_be_cleared(self) -> "AssetUpdate":
        # Sending null for a column that cannot be empty would otherwise fail inside the database as a 500.
        for name in ("asset_number", "name", "asset_type", "condition", "status"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name.replace('_', ' ').capitalize()} cannot be empty")
        if "asset_number" in self.model_fields_set:
            self.asset_number = self.asset_number.strip()
            if not self.asset_number:
                raise ValueError("Asset number cannot be empty")
        return self


class AssetDispose(BaseModel):
    """Retire an asset. A sale needs the price it sold for; the other ways of disposing of one have no proceeds."""
    method: str = Field(pattern=DISPOSAL_METHOD_PATTERN)
    disposed_on: date | None = None            # defaults to today
    proceeds: Decimal | None = Field(default=None, ge=0)
    notes: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def _proceeds_only_for_a_sale(self) -> "AssetDispose":
        if self.method == "sold":
            if self.proceeds is None or self.proceeds <= 0:
                raise ValueError("Enter the price the asset sold for")
        elif self.proceeds not in (None, 0):
            raise ValueError("Only a sale has proceeds")
        return self


class MaintenanceRecordCreate(BaseModel):
    maintenance_type: str = Field(pattern=MAINTENANCE_TYPE_PATTERN)
    maintenance_date: date
    description: str = Field(min_length=1, max_length=255)
    cost: Decimal | None = Field(default=None, ge=0)
    performed_by: str | None = None
    next_due_date: date | None = None


class MaintenanceRecordUpdate(BaseModel):
    maintenance_type: str | None = Field(default=None, pattern=MAINTENANCE_TYPE_PATTERN)
    maintenance_date: date | None = None
    description: str | None = Field(default=None, min_length=1, max_length=255)
    cost: Decimal | None = Field(default=None, ge=0)
    performed_by: str | None = None
    next_due_date: date | None = None

    @model_validator(mode="after")
    def _required_fields_cannot_be_cleared(self) -> "MaintenanceRecordUpdate":
        for name in ("maintenance_type", "maintenance_date", "description"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name.replace('_', ' ').capitalize()} cannot be empty")
        return self


class MaintenanceRecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    asset_id: uuid.UUID
    maintenance_type: str
    maintenance_date: date
    description: str
    cost: Decimal | None
    performed_by: str | None
    next_due_date: date | None


class AssetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    organization_id: uuid.UUID
    asset_number: str
    name: str
    asset_type: str
    category: str = "other_assets"      # derived from asset_type (see taxonomy.py)
    serial_number: str | None
    status: str
    condition: str
    acquisition_date: date | None
    acquisition_cost: Decimal | None
    useful_life_years: int | None
    salvage_value: Decimal | None
    warranty_expiry: date | None
    assigned_farm_id: uuid.UUID | None
    assigned_location_id: uuid.UUID | None
    supplier_id: uuid.UUID | None
    notes: str | None
    created_at: datetime
    current_value: Decimal | None  # spec §15 "depreciation" - derived, see service.depreciated_value
    total_maintenance_cost: Decimal  # spec §15 "repair costs" rolled up
    disposed_on: date | None = None
    disposal_method: str | None = None
    disposal_proceeds: Decimal | None = None
    disposal_book_value: Decimal | None = None
    disposal_gain_loss: Decimal | None = None   # proceeds - book value on the day (a loss is negative)
    disposal_notes: str | None = None
    purchase_recorded_at: datetime | None = None
    purchase_recorded_amount: Decimal | None = None


class AssetDetailOut(AssetOut):
    maintenance_records: list[MaintenanceRecordOut]
