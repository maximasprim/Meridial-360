"""Wider inventory categories and asset types (the check constraints only; no data is changed).

Revision ID: 0059
Revises: 0058

  * inventory_items.valid_category   - 6 categories -> 15 (feed additives, vet supplies, seeds, fertilizers,
                                       pesticides, fuel, spare parts, cleaning, bedding & packaging added)
  * assets.valid_asset_type          - 11 types -> 48 (grouped into 9 categories in the application; the category is
                                       derived from the type, so there is no new column)
Every value that was allowed before is still allowed, so no existing row is touched.
Downgrade maps rows that use a newer value back to 'supply' / 'other' before putting the old constraints back.
"""
from alembic import op

revision = "0059"
down_revision = "0058"
branch_labels = None
depends_on = None

OLD_ITEM_CATEGORIES = (
    "feed", "medicine", "vaccine", "supply",
    "equipment", "consumable",
)
NEW_ITEM_CATEGORIES = (
    "feed", "feed_additive", "medicine", "vaccine",
    "vet_supply", "seed", "fertilizer", "agrochemical",
    "fuel", "spare_part", "cleaning", "packaging",
    "supply", "equipment", "consumable",
)
OLD_ASSET_TYPES = (
    "tractor", "vehicle", "pump", "generator",
    "milking_equipment", "water_system", "building", "fence",
    "tool", "machinery", "other",
)
NEW_ASSET_TYPES = (
    "land_parcel", "fence", "road", "drainage",
    "building", "feedlot_pen", "livestock_shed", "feed_alley",
    "handling_race", "hay_store", "silage_bunker", "workshop_building",
    "borehole", "pump", "water_tank", "pipeline",
    "irrigation_equipment", "water_trough", "water_system", "tractor",
    "pickup", "truck", "trailer", "vehicle",
    "tmr_mixer", "forage_harvester", "baler", "mower",
    "plough", "sprayer", "milking_equipment", "machinery",
    "cattle_crush", "weigh_scale", "hurdles", "loading_ramp",
    "generator", "solar_system", "battery", "electrical_installation",
    "tool", "welder", "compressor", "power_tool",
    "computer", "printer", "cctv", "other",
)


def _in_list(values) -> str:
    return ",".join(f"'{v}'" for v in values)


def upgrade() -> None:
    op.drop_constraint("valid_category", "inventory_items", type_="check")
    op.create_check_constraint("valid_category", "inventory_items", f"category in ({_in_list(NEW_ITEM_CATEGORIES)})")
    op.drop_constraint("valid_asset_type", "assets", type_="check")
    op.create_check_constraint("valid_asset_type", "assets", f"asset_type in ({_in_list(NEW_ASSET_TYPES)})")


def downgrade() -> None:
    op.execute(f"UPDATE inventory_items SET category = 'supply' WHERE category NOT IN ({_in_list(OLD_ITEM_CATEGORIES)})")
    op.execute(f"UPDATE assets SET asset_type = 'other' WHERE asset_type NOT IN ({_in_list(OLD_ASSET_TYPES)})")
    op.drop_constraint("valid_category", "inventory_items", type_="check")
    op.create_check_constraint("valid_category", "inventory_items", f"category in ({_in_list(OLD_ITEM_CATEGORIES)})")
    op.drop_constraint("valid_asset_type", "assets", type_="check")
    op.create_check_constraint("valid_asset_type", "assets", f"asset_type in ({_in_list(OLD_ASSET_TYPES)})")
