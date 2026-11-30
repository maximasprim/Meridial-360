"""Asset categories and the types inside them: the one place that says which exist and how they are worded.

Pure data (no database, no framework). `asset_type` is what is stored on an asset; the category is derived from it, so
there is nothing extra to keep in step and every asset already recorded falls into a category.
The eleven types that existed before (tractor, vehicle, pump, generator, milking_equipment, water_system, building,
fence, tool, machinery, other) keep their stored values.
Adding a type means: add it here, add it to apps/web/src/lib/taxonomy.ts, and widen the `valid_asset_type` check
constraint on assets with a migration (see 0059).
"""
from __future__ import annotations

# (category value, category label, [(asset_type value, label), ...])
ASSET_CATEGORIES: tuple[tuple[str, str, tuple[tuple[str, str], ...]], ...] = (
    ("land", "Land & land improvements", (
        ("land_parcel", "Land parcel"), ("fence", "Fencing"), ("road", "Internal road"),
        ("drainage", "Drainage & erosion control"),
    )),
    ("buildings", "Buildings & livestock structures", (
        ("building", "Building"), ("feedlot_pen", "Feedlot pen"), ("livestock_shed", "Livestock shed"),
        ("feed_alley", "Feed alley"), ("handling_race", "Handling race"), ("hay_store", "Hay / feed store"),
        ("silage_bunker", "Silage bunker"), ("workshop_building", "Workshop"),
    )),
    ("water", "Water & irrigation", (
        ("borehole", "Borehole"), ("pump", "Pump"), ("water_tank", "Tank / reservoir"), ("pipeline", "Pipeline"),
        ("irrigation_equipment", "Irrigation equipment"), ("water_trough", "Watering trough"),
        ("water_system", "Water system"),
    )),
    ("vehicles", "Vehicles & tractors", (
        ("tractor", "Tractor"), ("pickup", "Pickup"), ("truck", "Truck"), ("trailer", "Transport trailer"),
        ("vehicle", "Other vehicle"),
    )),
    ("machinery", "Farm machinery & implements", (
        ("tmr_mixer", "TMR mixer"), ("forage_harvester", "Forage harvester"), ("baler", "Baler"), ("mower", "Mower"),
        ("plough", "Plough / disc plough"), ("sprayer", "Sprayer"), ("milking_equipment", "Milking equipment"),
        ("machinery", "Other machinery"),
    )),
    ("handling", "Livestock handling & weighing", (
        ("cattle_crush", "Cattle crush"), ("weigh_scale", "Weigh scale"), ("hurdles", "Portable hurdles"),
        ("loading_ramp", "Loading ramp"),
    )),
    ("power", "Power & utilities", (
        ("generator", "Generator"), ("solar_system", "Solar system"), ("battery", "Batteries"),
        ("electrical_installation", "Electrical installation"),
    )),
    ("workshop_it", "Workshop, office & IT", (
        ("tool", "Tools"), ("welder", "Welder"), ("compressor", "Compressor"), ("power_tool", "Power tools"),
        ("computer", "Computer"), ("printer", "Printer"), ("cctv", "CCTV equipment"),
    )),
    ("other_assets", "Other assets", (
        ("other", "Other"),
    )),
)

ASSET_TYPES: tuple[str, ...] = tuple(t for _c, _l, types in ASSET_CATEGORIES for t, _tl in types)
ASSET_TYPE_PATTERN = "^(" + "|".join(ASSET_TYPES) + ")$"
CATEGORY_LABELS: dict[str, str] = {c: label for c, label, _t in ASSET_CATEGORIES}
TYPE_LABELS: dict[str, str] = {t: tl for _c, _l, types in ASSET_CATEGORIES for t, tl in types}
CATEGORY_OF_TYPE: dict[str, str] = {t: c for c, _l, types in ASSET_CATEGORIES for t, _tl in types}
TYPES_IN_CATEGORY: dict[str, tuple[str, ...]] = {c: tuple(t for t, _tl in types) for c, _l, types in ASSET_CATEGORIES}


def category_for(asset_type: str) -> str:
    """The category an asset type belongs to (an unknown type is 'other_assets')."""
    return CATEGORY_OF_TYPE.get(asset_type, "other_assets")
