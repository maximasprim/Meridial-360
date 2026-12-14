import uuid
from datetime import date, datetime, timezone

from sqlalchemy import Boolean, CheckConstraint, String, Numeric, Date, DateTime, Integer, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, UUIDPKMixin

TRANSACTION_TYPES = ("income", "expense")
# Spec §23 category list.
TRANSACTION_CATEGORIES = (
    "livestock_sale", "milk_sale", "other_revenue",
    "livestock_acquisition", "feed", "veterinary", "labour", "transport",
    "utilities", "maintenance", "equipment", "marketing", "payment_processing_fee", "other_expense",
    # added with the sub-farm / activity reporting work
    "crop_sale", "fodder_sale", "poultry_sale", "egg_sale", "fish_sale", "rabbit_sale", "training_revenue",
    "seed", "fertilizer", "chemicals", "fuel", "lease", "insurance",
    "asset_sale",           # proceeds from selling an asset (shop order or a direct sale)
)
ACTIVITIES = ("livestock", "feedlot", "dairy", "crops", "fodder", "poultry", "fish", "rabbits", "training", "general")


class FinanceTransaction(Base, UUIDPKMixin):
    """Spec §23. Append-only ledger - corrections are new entries (e.g. a
    reversing transaction), never edits, same principle as the inventory
    stock ledger (§14)."""
    __tablename__ = "finance_transactions"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    production_cycle_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("production_cycles.id"), nullable=True, index=True)
    transaction_type: Mapped[str] = mapped_column(String(16), index=True)  # income | expense
    category: Mapped[str] = mapped_column(String(32), index=True)
    amount: Mapped[float] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(8), default="KES")
    reference_type: Mapped[str | None] = mapped_column(String(32), nullable=True)  # order|animal|payment|manual
    reference_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    transaction_date: Mapped[date] = mapped_column(Date, index=True)
    # Optional reporting dimensions (NULL for older rows and for entries that did not specify them)
    farm_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("farms.id"), nullable=True, index=True)
    activity: Mapped[str | None] = mapped_column(String(24), nullable=True, index=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class Invoice(Base, UUIDPKMixin):
    """Spec §59. `invoice_number` is sequential per organization (via
    InvoiceCounter below), not globally - matches spec §60's per-org
    'invoice prefix' configuration concept."""
    __tablename__ = "invoices"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    invoice_number: Mapped[str] = mapped_column(String(32), index=True)
    subtotal: Mapped[float] = mapped_column(Numeric(12, 2))
    tax_amount: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    total: Mapped[float] = mapped_column(Numeric(12, 2))
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class InvoiceCounter(Base):
    """One row per organization; incremented under a row lock to hand out
    gap-free sequential invoice numbers safely under concurrent order-paid
    events (same locking pattern as commerce/service.py's animal row locks)."""
    __tablename__ = "invoice_counters"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    next_number: Mapped[int] = mapped_column(Integer, default=1)


class FinanceStockLink(Base, UUIDPKMixin):
    """Ties a ledger expense to the stock movement (consumption / wastage / expiry) that produced it, and records whether
    its cost was ESTIMATED because the caller gave none. Lives beside the two append-only ledgers instead of as a column
    on them. Written in the SAME transaction as the movement and the expense, so the three exist together or not at all."""
    __tablename__ = "finance_stock_links"
    __table_args__ = (
        UniqueConstraint("finance_transaction_id", name="uq_stock_link_transaction"),
        UniqueConstraint("stock_movement_id", name="uq_stock_link_movement"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    finance_transaction_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("finance_transactions.id"))
    stock_movement_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("stock_movements.id"))
    cost_estimated: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class StockCostReview(Base, UUIDPKMixin):
    """An estimated stock cost that someone confirmed or corrected (once per movement). A correction also points at the
    adjusting ledger row it created, because the ledger itself is never edited."""
    __tablename__ = "stock_cost_reviews"
    __table_args__ = (UniqueConstraint("stock_movement_id", name="uq_stock_cost_review_movement"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    stock_movement_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("stock_movements.id"))
    old_unit_cost: Mapped[float] = mapped_column(Numeric(12, 2))
    new_unit_cost: Mapped[float] = mapped_column(Numeric(12, 2))
    adjustment_transaction_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("finance_transactions.id"), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


EQUITY_ENTRY_TYPES = ("opening_balance", "capital_contribution", "drawing", "loan_received", "loan_repayment", "transfer")
# The kinds of account money moves through. Anything not yet classified is shown separately, never guessed.
PAYMENT_ACCOUNTS = ("cash", "bank", "mobile_money")


class FinanceEquityEntry(Base, UUIDPKMixin):
    """Money that moves without being income or expense: the cash the business started with, capital the owner puts in,
    drawings the owner takes out, a loan received, a loan repayment (principal only; interest is an ordinary expense) and a
    transfer between two of the business's own accounts. `payment_account` is the account the money moved through (the
    "from" account of a transfer); `to_account` is only for transfers. Append-only (a mistake is fixed with an opposite
    entry), like the rest of the finance data."""
    __tablename__ = "finance_equity_entries"
    __table_args__ = (
        CheckConstraint("entry_type in ('opening_balance','capital_contribution','drawing','loan_received','loan_repayment','transfer')",
                        name="valid_equity_entry_type"),
        CheckConstraint("amount > 0", name="equity_entry_amount_positive"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    entry_type: Mapped[str] = mapped_column(String(24))
    amount: Mapped[float] = mapped_column(Numeric(12, 2))
    entry_date: Mapped[date] = mapped_column(Date, index=True)
    payment_account: Mapped[str | None] = mapped_column(String(16), nullable=True)
    to_account: Mapped[str | None] = mapped_column(String(16), nullable=True)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class CashAccountAssignment(Base, UUIDPKMixin):
    """Which kind of account (cash on hand, bank, mobile money) a payment went through, for a record that did not say: a
    ledger row, a purchase-order payment, a cash stock purchase. Keyed by that record's id. The ledgers are append-only, so
    this lives beside them; the LATEST assignment for a source wins, which is how a wrong one is corrected."""
    __tablename__ = "cash_account_assignments"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    payment_account: Mapped[str] = mapped_column(String(16))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class FinanceAssetLink(Base, UUIDPKMixin):
    """"KES `amount` of this ledger expense paid for this asset" - so the formal books treat that part as an investment (a
    fixed asset that depreciates) and not as an expense. For expenses that did not come from the asset's own "record
    purchase" (a purchase order, a hand-entered Equipment expense). Append-only; the LATEST row for an expense and asset
    wins, and amount 0 undoes the link."""
    __tablename__ = "finance_asset_links"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    finance_transaction_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("finance_transactions.id"), index=True)
    asset_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("assets.id"), index=True)
    amount: Mapped[float] = mapped_column(Numeric(12, 2))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
