import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

TRANSACTION_TYPE_PATTERN = "^(income|expense)$"
CATEGORY_PATTERN = (
    "^(livestock_sale|milk_sale|other_revenue|livestock_acquisition|feed|veterinary|"
    "labour|transport|utilities|maintenance|equipment|marketing|payment_processing_fee|other_expense|"
    "crop_sale|fodder_sale|poultry_sale|egg_sale|fish_sale|rabbit_sale|training_revenue|"
    "seed|fertilizer|chemicals|fuel|lease|insurance|asset_sale|"
    # added in migration 0067
    "manure_sale|hides_skins_sale|breeding_service|grants_subsidies|rental_income|interest_income|"
    "bank_charges|mobile_money_charges|interest_expense|taxes_licenses|professional_fees|communication|packaging|breeding_costs)$"
)
PAYMENT_ACCOUNT_PATTERN = "^(cash|bank|mobile_money)$"
ACTIVITY_PATTERN = "^(livestock|feedlot|dairy|crops|fodder|poultry|fish|rabbits|training|general)$"


class FinanceTransactionCreate(BaseModel):
    transaction_type: str = Field(pattern=TRANSACTION_TYPE_PATTERN)
    category: str = Field(pattern=CATEGORY_PATTERN)
    amount: Decimal = Field(gt=0)
    transaction_date: date
    description: str | None = None
    farm_id: uuid.UUID | None = None
    activity: str | None = Field(default=None, pattern=ACTIVITY_PATTERN)
    production_cycle_id: uuid.UUID | None = None
    # Which kind of account the money moved through. Optional: when left out the formal accounts work it out from the sale or
    # purchase order it belongs to, or show it as "not yet classified" until someone assigns it.
    payment_account: str | None = Field(default=None, pattern=PAYMENT_ACCOUNT_PATTERN)


class FinanceTransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    transaction_type: str
    category: str
    amount: Decimal
    currency: str
    reference_type: str | None
    reference_id: uuid.UUID | None
    description: str | None
    transaction_date: date
    farm_id: uuid.UUID | None = None
    activity: str | None = None
    production_cycle_id: uuid.UUID | None = None      # the explicit tag (rows traced to a cycle through their animal carry none)
    effective_cycle_id: uuid.UUID | None = None       # tag, else the cycle derived through the reference
    created_by: uuid.UUID | None
    created_at: datetime
    # Set when the row is the expense of stock that was used up (see finance/stock_posting.py)
    stock_movement_id: uuid.UUID | None = None
    cost_estimated: bool = False      # True while the cost is a FIFO estimate nobody has confirmed or corrected
    cost_reviewed: bool = False       # an estimate that has since been confirmed or corrected


class FinanceSummary(BaseModel):
    start_date: date
    end_date: date
    total_income: Decimal
    total_expense: Decimal
    net_income: Decimal
    income_by_category: dict[str, Decimal]
    expense_by_category: dict[str, Decimal]
    estimated_expense: Decimal = Decimal("0")   # part of total_expense that still rests on an unconfirmed cost estimate
    # Investments (assets kept for years). By default a purchase is NOT an expense: depreciation and the book value of assets
    # sold appear in expense_by_category instead ("depreciation", "asset_book_value_sold"). capital_purchases is what was spent
    # on them in the period and asset_sale_proceeds what they were sold for, both for information. investments_as_expenses is
    # true when the old way was asked for (a purchase counted in full) or the summary is filtered by cycle.
    capital_purchases: Decimal = Decimal("0")
    asset_sale_proceeds: Decimal = Decimal("0")
    investments_as_expenses: bool = False


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    order_id: uuid.UUID
    customer_id: uuid.UUID
    invoice_number: str
    subtotal: Decimal
    tax_amount: Decimal
    total: Decimal
    issued_at: datetime


class EquityEntryCreate(BaseModel):
    """Funding and transfers. `payment_account` is the account the money moved through (the FROM account of a transfer);
    `to_account` is for transfers only. Loans and transfers must say which account; for the older three kinds it is optional
    (left out, it shows as not yet classified)."""
    entry_type: str = Field(pattern="^(opening_balance|capital_contribution|drawing|loan_received|loan_repayment|transfer)$")
    amount: Decimal = Field(gt=0)
    entry_date: date
    note: str | None = Field(default=None, max_length=255)
    payment_account: str | None = Field(default=None, pattern=PAYMENT_ACCOUNT_PATTERN)
    to_account: str | None = Field(default=None, pattern=PAYMENT_ACCOUNT_PATTERN)

    @model_validator(mode="after")
    def _shape(self):
        if self.entry_type == "transfer":
            if not self.payment_account or not self.to_account:
                raise ValueError("A transfer needs both the account it comes from and the account it goes to")
            if self.payment_account == self.to_account:
                raise ValueError("A transfer must be between two different accounts")
        else:
            if self.to_account:
                raise ValueError("to_account is only for transfers")
            if self.entry_type in ("loan_received", "loan_repayment") and not self.payment_account:
                raise ValueError("Say which account the loan money went into or came out of")
        return self


class EquityEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    entry_type: str
    amount: Decimal
    entry_date: date
    note: str | None
    created_by: uuid.UUID | None
    created_at: datetime
    payment_account: str | None = None
    to_account: str | None = None


class AssignCashRequest(BaseModel):
    """Say which kind of account these payments went through. Use it on records that did not say (they show as not yet
    classified), or to correct one that was derived wrongly."""
    source_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    payment_account: str = Field(pattern=PAYMENT_ACCOUNT_PATTERN)


class AssetLinkRequest(BaseModel):
    """Say that `amount` of an expense paid for an asset (an investment, not an expense). Give 0 to undo a link."""
    finance_transaction_id: uuid.UUID
    asset_id: uuid.UUID
    amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)


class CostReviewRequest(BaseModel):
    """Leave unit_cost out (or give the same one) to confirm the estimate; give a different one to correct it."""
    unit_cost: Decimal | None = Field(default=None, ge=0)
    reason: str | None = Field(default=None, max_length=255)
