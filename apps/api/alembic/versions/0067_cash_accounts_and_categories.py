"""Separate cash, bank and mobile money; loans and transfers; more ledger categories.

Revision ID: 0067
Revises: 0066

Three changes, all additive (every existing row already satisfies the wider rules, nothing is rewritten):

  * cash_account_assignments  says which kind of account a payment went through (cash on hand, bank, mobile money) for a
                              ledger row, a PO payment, a cash stock purchase... The ledger and the stock ledger are
                              append-only and never recorded this, so it lives beside them. Latest assignment wins, which
                              is how a wrong one is corrected. Append-only (same trigger function as the other ledgers).
  * finance_equity_entries    (this is "Funding & transfers" in the app) gains which account the money moved through, and
                              three new kinds: a loan received, a loan repayment (principal) and a transfer between two
                              of the business's own accounts (bank deposit, cash withdrawal, M-Pesa to bank).
  * finance_transactions.valid_category  is widened with income and expense categories the farm needs (below). The same
                              pattern as migration 0060.

New income categories:  manure_sale, hides_skins_sale, breeding_service, grants_subsidies, rental_income, interest_income
New expense categories: bank_charges, mobile_money_charges, interest_expense, taxes_licenses, professional_fees,
                        communication, packaging, breeding_costs

Downgrade stops if any ledger row uses a new category or any funding entry uses a new kind: removing the rule would
corrupt history, and the ledgers cannot be edited to fix it.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0067"
down_revision = "0066"
branch_labels = None
depends_on = None

OLD_CATEGORIES = (
    "livestock_sale", "milk_sale", "other_revenue", "livestock_acquisition", "feed", "veterinary", "labour", "transport",
    "utilities", "maintenance", "equipment", "marketing", "payment_processing_fee", "other_expense", "crop_sale", "fodder_sale",
    "poultry_sale", "egg_sale", "fish_sale", "rabbit_sale", "training_revenue", "seed", "fertilizer", "chemicals", "fuel", "lease",
    "insurance", "asset_sale",
)
NEW_ONLY = (
    "manure_sale", "hides_skins_sale", "breeding_service", "grants_subsidies", "rental_income", "interest_income",
    "bank_charges", "mobile_money_charges", "interest_expense", "taxes_licenses", "professional_fees", "communication",
    "packaging", "breeding_costs",
)
OLD_EQUITY_TYPES = ("opening_balance", "capital_contribution", "drawing")
NEW_EQUITY_TYPES = OLD_EQUITY_TYPES + ("loan_received", "loan_repayment", "transfer")
ACCOUNTS = ("cash", "bank", "mobile_money")


def _in(values) -> str:
    return ", ".join(f"'{v}'" for v in values)


def upgrade() -> None:
    # ---- ledger categories
    op.drop_constraint("valid_category", "finance_transactions", type_="check")
    op.create_check_constraint("valid_category", "finance_transactions", f"category in ({_in(OLD_CATEGORIES + NEW_ONLY)})")

    # ---- which account a payment went through
    op.create_table(
        "cash_account_assignments",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("source_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("payment_account", sa.String(16), nullable=False),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(f"payment_account in ({_in(ACCOUNTS)})", name="valid_assignment_account"),
    )
    op.create_index("ix_cash_account_assignments_organization_id", "cash_account_assignments", ["organization_id"])
    op.create_index("ix_cash_account_assignments_source_id", "cash_account_assignments", ["source_id"])
    op.execute("""
        CREATE TRIGGER cash_account_assignments_append_only
        BEFORE UPDATE OR DELETE ON cash_account_assignments
        FOR EACH ROW EXECUTE FUNCTION reject_audit_log_mutation();
    """)

    # ---- funding entries: account, loans, transfers
    op.add_column("finance_equity_entries", sa.Column("payment_account", sa.String(16), nullable=True))
    op.add_column("finance_equity_entries", sa.Column("to_account", sa.String(16), nullable=True))
    op.drop_constraint("valid_equity_entry_type", "finance_equity_entries", type_="check")
    op.create_check_constraint("valid_equity_entry_type", "finance_equity_entries", f"entry_type in ({_in(NEW_EQUITY_TYPES)})")
    op.create_check_constraint(
        "valid_equity_accounts", "finance_equity_entries",
        f"(payment_account is null or payment_account in ({_in(ACCOUNTS)})) and (to_account is null or to_account in ({_in(ACCOUNTS)}))")
    op.create_check_constraint(
        "equity_entry_shape", "finance_equity_entries",
        "((entry_type = 'transfer' and payment_account is not null and to_account is not null and payment_account <> to_account)"
        " or (entry_type <> 'transfer' and to_account is null))"
        " and (entry_type not in ('loan_received', 'loan_repayment') or payment_account is not null)")


def downgrade() -> None:
    conn = op.get_bind()
    used_cat = conn.execute(sa.text(f"select count(*) from finance_transactions where category in ({_in(NEW_ONLY)})")).scalar_one()
    used_kind = conn.execute(sa.text("select count(*) from finance_equity_entries where entry_type in ('loan_received', 'loan_repayment', 'transfer')")).scalar_one()
    if used_cat or used_kind:
        raise RuntimeError(
            f"Cannot downgrade: {used_cat} ledger row(s) use a category added in 0067 and {used_kind} funding entr(ies) are loans or "
            "transfers. The ledgers are append-only, so they cannot be rewritten to fit the older rules.")
    op.drop_constraint("equity_entry_shape", "finance_equity_entries", type_="check")
    op.drop_constraint("valid_equity_accounts", "finance_equity_entries", type_="check")
    op.drop_constraint("valid_equity_entry_type", "finance_equity_entries", type_="check")
    op.create_check_constraint("valid_equity_entry_type", "finance_equity_entries", f"entry_type in ({_in(OLD_EQUITY_TYPES)})")
    op.drop_column("finance_equity_entries", "to_account")
    op.drop_column("finance_equity_entries", "payment_account")

    op.execute("DROP TRIGGER IF EXISTS cash_account_assignments_append_only ON cash_account_assignments;")
    op.drop_table("cash_account_assignments")

    op.drop_constraint("valid_category", "finance_transactions", type_="check")
    op.create_check_constraint("valid_category", "finance_transactions", f"category in ({_in(OLD_CATEGORIES)})")
