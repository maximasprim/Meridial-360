import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

STATUS_PATTERN = "^(requested|approved|ordered|received|invoiced|paid|rejected|cancelled)$"
PAYMENT_METHOD_PATTERN = "^(cash|bank|mobile_money|cheque)$"
# Finance categories a purchase line can be booked under (all exist in the finance ledger).
EXPENSE_CATEGORIES = ("feed", "veterinary", "labour", "transport", "utilities", "maintenance", "equipment", "marketing",
                      "seed", "fertilizer", "chemicals", "fuel", "lease", "insurance", "other_expense")
EXPENSE_CATEGORY_PATTERN = "^(" + "|".join(EXPENSE_CATEGORIES) + ")$"


class SupplierCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    contact_person: str | None = None
    phone: str | None = None
    email: EmailStr | None = None
    address: str | None = None
    tax_pin: str | None = None
    products_supplied: str | None = None
    payment_terms: str | None = None
    notes: str | None = None


class SupplierUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    contact_person: str | None = None
    phone: str | None = None
    email: EmailStr | None = None
    address: str | None = None
    tax_pin: str | None = None
    products_supplied: str | None = None
    payment_terms: str | None = None
    is_active: bool | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _required_fields_cannot_be_cleared(self) -> "SupplierUpdate":
        for name in ("name", "is_active"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name.replace('_', ' ').capitalize()} cannot be empty")
        return self


class SupplierOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    organization_id: uuid.UUID
    name: str
    contact_person: str | None
    phone: str | None
    email: str | None
    address: str | None
    tax_pin: str | None
    products_supplied: str | None
    payment_terms: str | None
    is_active: bool
    notes: str | None
    created_at: datetime


class PurchaseOrderItemCreate(BaseModel):
    inventory_item_id: uuid.UUID | None = None
    description: str = Field(min_length=1, max_length=255)
    quantity: Decimal = Field(gt=0)
    unit_cost: Decimal = Field(ge=0)
    expense_category: str | None = Field(default=None, pattern=EXPENSE_CATEGORY_PATTERN)

    @model_validator(mode="after")
    def _stock_lines_have_no_category(self) -> "PurchaseOrderItemCreate":
        if self.inventory_item_id is not None and self.expense_category is not None:
            raise ValueError("A stock item is booked to Finance when it is used, so it takes no expense category")
        return self


class PurchaseOrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    inventory_item_id: uuid.UUID | None
    description: str
    quantity: Decimal
    unit_cost: Decimal
    expense_category: str | None = None


class PurchaseOrderCreate(BaseModel):
    """Creating a PO always starts it at 'requested' (spec §26 lifecycle) -
    there is no way to create one pre-approved, matching the equivalent
    'no fast-path around required states' rule already enforced for orders
    and animal status in commerce/livestock."""
    supplier_id: uuid.UUID
    expected_delivery_date: date | None = None
    notes: str | None = None
    items: list[PurchaseOrderItemCreate] = Field(min_length=1)
    production_cycle_id: uuid.UUID | None = None


class PurchaseOrderUpdate(BaseModel):
    """Correct a purchase order. What can change depends on how far the order has got (see service.update_purchase_order):
    lines, supplier and number only before goods are received; notes and dates always; payment details once paid."""
    po_number: str | None = Field(default=None, min_length=1, max_length=32)
    supplier_id: uuid.UUID | None = None
    order_date: date | None = None
    expected_delivery_date: date | None = None
    notes: str | None = Field(default=None, max_length=255)
    production_cycle_id: uuid.UUID | None = None
    paid_on: date | None = None
    payment_method: str | None = Field(default=None, pattern=PAYMENT_METHOD_PATTERN)
    payment_reference: str | None = Field(default=None, max_length=64)
    items: list[PurchaseOrderItemCreate] | None = Field(default=None, min_length=1)

    @field_validator("po_number", "payment_reference", mode="before")
    @classmethod
    def _strip(cls, v):
        return v.strip() if isinstance(v, str) else v

    @model_validator(mode="after")
    def _required_fields_cannot_be_cleared(self) -> "PurchaseOrderUpdate":
        for name in ("po_number", "supplier_id", "items"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name.replace('_', ' ').capitalize()} cannot be empty")
        if "po_number" in self.model_fields_set and not self.po_number:
            raise ValueError("Po number cannot be empty")
        return self


class PurchaseOrderStatusUpdate(BaseModel):
    status: str = Field(pattern=STATUS_PATTERN)
    reason: str | None = None
    # Required when marking an order paid: when, how, and the cheque / bank / M-Pesa reference.
    paid_on: date | None = None
    payment_method: str | None = Field(default=None, pattern=PAYMENT_METHOD_PATTERN)
    payment_reference: str | None = Field(default=None, max_length=64)

    @field_validator("payment_reference", mode="before")
    @classmethod
    def _clean(cls, v):
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v

    @model_validator(mode="after")
    def _paying_needs_the_details(self) -> "PurchaseOrderStatusUpdate":
        if self.status == "paid":
            if self.payment_method is None:
                raise ValueError("Say how it was paid (cash, bank, mobile money or cheque)")
            if self.paid_on is not None and self.paid_on > date.today():
                raise ValueError("The payment date cannot be in the future")
        return self


class PurchaseOrderStatusEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    from_status: str | None
    to_status: str
    reason: str | None
    changed_by: uuid.UUID | None
    changed_at: datetime


class PurchaseOrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    organization_id: uuid.UUID
    supplier_id: uuid.UUID
    po_number: str
    status: str
    order_date: date | None
    expected_delivery_date: date | None
    notes: str | None
    requested_by: uuid.UUID | None
    approved_by: uuid.UUID | None
    production_cycle_id: uuid.UUID | None = None
    total_amount: Decimal
    items: list[PurchaseOrderItemOut]
    created_at: datetime
    paid_on: date | None = None
    payment_method: str | None = None
    payment_reference: str | None = None
    finance_recorded: bool = False          # the non-stock lines have been booked to Finance
    finance_amount: Decimal = Decimal("0")  # what is (or will be) booked to Finance: the lines that are not stock items


class PurchaseOrderDetailOut(PurchaseOrderOut):
    status_history: list[PurchaseOrderStatusEventOut]
