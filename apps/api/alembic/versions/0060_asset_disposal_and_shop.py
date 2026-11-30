"""Asset disposal, and assets in the public shop.

Revision ID: 0060
Revises: 0059

  * assets: disposed_on, disposal_method, disposal_proceeds, disposal_book_value, disposal_notes (all nullable) and two new
    statuses, 'for_sale' (listed on the shop) and 'reserved' (held by a shop order).
  * finance_transactions.valid_category: adds 'asset_sale' (income from selling an asset).
  * listings.asset_id / order_items.asset_id: a listing or an order line can now be an asset. The "exactly one product"
    checks become "exactly one of animal, crop planting, asset", and an asset can have only one active listing, as an
    animal can (partial unique index).
Nothing existing is changed: every row already satisfies the wider rules.
Downgrade stops if an asset listing or order line exists (removing it would corrupt the order history).
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0060"
down_revision = "0059"
branch_labels = None
depends_on = None

OLD_STATUSES = ("in_use", "in_storage", "under_maintenance", "disposed")
NEW_STATUSES = ("in_use", "in_storage", "under_maintenance", "for_sale", "reserved", "disposed")
OLD_FINANCE_CATEGORIES = (
    "livestock_sale", "milk_sale", "other_revenue", "livestock_acquisition",
    "feed", "veterinary", "labour", "transport",
    "utilities", "maintenance", "equipment", "marketing",
    "payment_processing_fee", "other_expense", "crop_sale", "fodder_sale",
    "poultry_sale", "egg_sale", "fish_sale", "rabbit_sale",
    "training_revenue", "seed", "fertilizer", "chemicals",
    "fuel", "lease", "insurance",
)
NEW_FINANCE_CATEGORIES = (
    "livestock_sale", "milk_sale", "other_revenue", "livestock_acquisition",
    "feed", "veterinary", "labour", "transport",
    "utilities", "maintenance", "equipment", "marketing",
    "payment_processing_fee", "other_expense", "crop_sale", "fodder_sale",
    "poultry_sale", "egg_sale", "fish_sale", "rabbit_sale",
    "training_revenue", "seed", "fertilizer", "chemicals",
    "fuel", "lease", "insurance", "asset_sale",
)


def _in_list(values) -> str:
    return ",".join(f"'{v}'" for v in values)


def upgrade() -> None:
    # ---- assets: disposal details + the two shop statuses
    op.add_column("assets", sa.Column("disposed_on", sa.Date, nullable=True))
    op.add_column("assets", sa.Column("disposal_method", sa.String(16), nullable=True))
    op.add_column("assets", sa.Column("disposal_proceeds", sa.Numeric(12, 2), nullable=True))
    op.add_column("assets", sa.Column("disposal_book_value", sa.Numeric(12, 2), nullable=True))
    op.add_column("assets", sa.Column("disposal_notes", sa.String(255), nullable=True))
    op.drop_constraint("valid_asset_status", "assets", type_="check")
    op.create_check_constraint("valid_asset_status", "assets", f"status in ({_in_list(NEW_STATUSES)})")
    op.create_check_constraint("valid_disposal_method", "assets",
                               "disposal_method is null or disposal_method in ('sold','scrapped','donated','lost')")

    # ---- finance: income from selling an asset
    op.drop_constraint("valid_category", "finance_transactions", type_="check")
    op.create_check_constraint("valid_category", "finance_transactions", f"category in ({_in_list(NEW_FINANCE_CATEGORIES)})")

    # ---- listings and order lines can be an asset
    op.add_column("listings", sa.Column("asset_id", pg.UUID(as_uuid=True), sa.ForeignKey("assets.id"), nullable=True))
    op.create_index("ix_listings_asset_id", "listings", ["asset_id"])
    op.drop_constraint("listing_exactly_one_product", "listings", type_="check")
    op.create_check_constraint(
        "listing_exactly_one_product", "listings",
        "((animal_id IS NOT NULL)::int + (crop_planting_id IS NOT NULL)::int + (asset_id IS NOT NULL)::int) = 1",
    )
    op.execute("""
        CREATE UNIQUE INDEX uq_listings_active_asset
        ON listings (asset_id)
        WHERE is_active = true AND asset_id IS NOT NULL;
    """)
    op.add_column("order_items", sa.Column("asset_id", pg.UUID(as_uuid=True), sa.ForeignKey("assets.id"), nullable=True))
    op.create_index("ix_order_items_asset_id", "order_items", ["asset_id"])
    op.drop_constraint("order_item_exactly_one_product", "order_items", type_="check")
    op.create_check_constraint(
        "order_item_exactly_one_product", "order_items",
        "((animal_id IS NOT NULL)::int + (crop_planting_id IS NOT NULL)::int + (asset_id IS NOT NULL)::int) = 1",
    )


def downgrade() -> None:
    bind = op.get_bind()
    for table in ("listings", "order_items"):
        if bind.execute(sa.text(f"SELECT 1 FROM {table} WHERE asset_id IS NOT NULL LIMIT 1")).first():
            raise RuntimeError(f"Cannot downgrade: {table} still has asset rows. Remove them first.")

    op.drop_constraint("order_item_exactly_one_product", "order_items", type_="check")
    op.create_check_constraint(
        "order_item_exactly_one_product", "order_items",
        "(animal_id IS NOT NULL AND crop_planting_id IS NULL) OR (animal_id IS NULL AND crop_planting_id IS NOT NULL)",
    )
    op.drop_index("ix_order_items_asset_id", table_name="order_items")
    op.drop_column("order_items", "asset_id")
    op.execute("DROP INDEX IF EXISTS uq_listings_active_asset;")
    op.drop_constraint("listing_exactly_one_product", "listings", type_="check")
    op.create_check_constraint(
        "listing_exactly_one_product", "listings",
        "(animal_id IS NOT NULL AND crop_planting_id IS NULL) OR (animal_id IS NULL AND crop_planting_id IS NOT NULL)",
    )
    op.drop_index("ix_listings_asset_id", table_name="listings")
    op.drop_column("listings", "asset_id")

    op.execute("UPDATE finance_transactions SET category = 'other_revenue' WHERE category = 'asset_sale'")
    op.drop_constraint("valid_category", "finance_transactions", type_="check")
    op.create_check_constraint("valid_category", "finance_transactions", f"category in ({_in_list(OLD_FINANCE_CATEGORIES)})")

    op.execute("UPDATE assets SET status = 'in_use' WHERE status IN ('for_sale', 'reserved')")
    op.drop_constraint("valid_disposal_method", "assets", type_="check")
    op.drop_constraint("valid_asset_status", "assets", type_="check")
    op.create_check_constraint("valid_asset_status", "assets", f"status in ({_in_list(OLD_STATUSES)})")
    for column in ("disposal_notes", "disposal_book_value", "disposal_proceeds", "disposal_method", "disposed_on"):
        op.drop_column("assets", column)
