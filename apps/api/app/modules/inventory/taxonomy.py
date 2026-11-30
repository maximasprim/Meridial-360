"""Inventory categories: the one place that says which categories exist, how they are grouped and worded.

Pure data (no database, no framework) so schemas, models, the finance hook and the tests can all import it.

The stored value of a category never changes once it is in use. "medicine" is shown to people as "Animal drugs", but its
stored value stays "medicine" because the health module and the finance hook already know it by that name.
Adding a category means: add it here, add it to the frontend list in apps/web/src/lib/taxonomy.ts, and widen the
`valid_category` check constraint on inventory_items with a migration (see 0059).
"""
from __future__ import annotations

import re

GROUP_ANIMAL = "Animal health & nutrition"
GROUP_CROPS = "Crops & land"
GROUP_OPERATIONS = "Operations"
GROUP_GENERAL = "General"
INVENTORY_GROUPS = (GROUP_ANIMAL, GROUP_CROPS, GROUP_OPERATIONS, GROUP_GENERAL)

# (stored value, label, group, examples)
INVENTORY_CATEGORIES: tuple[tuple[str, str, str, str], ...] = (
    ("feed", "Animal feed", GROUP_ANIMAL, "Hay, silage, dairy meal, maize germ, TMR ingredients"),
    ("feed_additive", "Feed additives & minerals", GROUP_ANIMAL, "Mineral licks, premixes, buffers, binders, molasses"),
    ("medicine", "Animal drugs", GROUP_ANIMAL, "Antibiotics, dewormers, acaricides, vitamins, anti-inflammatories"),
    ("vaccine", "Vaccines", GROUP_ANIMAL, "FMD, LSD, anthrax, brucellosis and other vaccines"),
    ("vet_supply", "Vet & animal-care supplies", GROUP_ANIMAL, "Syringes, needles, gloves, ear tags, hoof-care items"),
    ("seed", "Seeds & planting material", GROUP_CROPS, "Maize, sorghum, grass and legume seed, seedlings"),
    ("fertilizer", "Fertilizers", GROUP_CROPS, "DAP, CAN, urea, manure, foliar feeds"),
    ("agrochemical", "Pesticides & herbicides", GROUP_CROPS, "Herbicides, insecticides, fungicides"),
    ("fuel", "Fuel & lubricants", GROUP_OPERATIONS, "Diesel, petrol, engine oil, grease, hydraulic oil"),
    ("spare_part", "Spare parts", GROUP_OPERATIONS, "Filters, belts, tyres, batteries, pump and machine parts"),
    ("cleaning", "Cleaning & disinfectants", GROUP_OPERATIONS, "Disinfectants, footbath chemicals, detergents, sanitisers"),
    ("packaging", "Bedding & packaging", GROUP_OPERATIONS, "Bedding, sacks, bags, twine, wrap, crates"),
    ("supply", "General supplies", GROUP_GENERAL, "Anything used on the farm that fits no other category"),
    ("equipment", "Tools & small equipment", GROUP_GENERAL, "Hand tools, buckets, hoses, small gear that is not an asset"),
    ("consumable", "Other consumables", GROUP_GENERAL, "Stationery, protective clothing, one-off items"),
)

ITEM_CATEGORIES: tuple[str, ...] = tuple(c[0] for c in INVENTORY_CATEGORIES)
CATEGORY_LABELS: dict[str, str] = {c[0]: c[1] for c in INVENTORY_CATEGORIES}
CATEGORY_GROUPS: dict[str, str] = {c[0]: c[2] for c in INVENTORY_CATEGORIES}
CATEGORY_PATTERN = "^(" + "|".join(ITEM_CATEGORIES) + ")$"

# Which finance category the cost of using each item is booked under (the finance categories already exist).
# Anything not listed here is booked as "other_expense", exactly as before.
FINANCE_CATEGORY_FOR_ITEM: dict[str, str] = {
    "feed": "feed", "feed_additive": "feed",
    "medicine": "veterinary", "vaccine": "veterinary", "vet_supply": "veterinary",
    "seed": "seed", "fertilizer": "fertilizer", "agrochemical": "chemicals",
    "fuel": "fuel", "spare_part": "maintenance",
}

# Other ways people write a category (CSV imports, API clients) -> the stored value.
_ALIASES: dict[str, str] = {
    "animal drug": "medicine", "animal drugs": "medicine", "animal_drug": "medicine", "drug": "medicine",
    "drugs": "medicine", "medicines": "medicine", "vaccines": "vaccine",
    "mineral": "feed_additive", "minerals": "feed_additive", "additive": "feed_additive", "additives": "feed_additive",
    "seeds": "seed", "fertiliser": "fertilizer", "fertilisers": "fertilizer", "fertilizers": "fertilizer",
    "pesticide": "agrochemical", "pesticides": "agrochemical", "herbicide": "agrochemical", "herbicides": "agrochemical",
    "chemical": "agrochemical", "chemicals": "agrochemical",
    "diesel": "fuel", "petrol": "fuel", "lubricant": "fuel", "lubricants": "fuel",
    "spare parts": "spare_part", "spares": "spare_part", "spare": "spare_part",
    "disinfectant": "cleaning", "disinfectants": "cleaning", "detergent": "cleaning",
    "bedding": "packaging", "package": "packaging",
    "supplies": "supply", "tool": "equipment", "tools": "equipment", "consumables": "consumable",
}


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.strip().lower()).strip("_")


_LOOKUP: dict[str, str] = {}
for _value, _label, _group, _hint in INVENTORY_CATEGORIES:
    _LOOKUP[_key(_value)] = _value
    _LOOKUP[_key(_label)] = _value
for _alias, _value in _ALIASES.items():
    _LOOKUP[_key(_alias)] = _value


def normalize_category(raw):
    """'Animal Drugs', 'animal_drug', 'Medicine' -> 'medicine'. Anything unrecognised is returned unchanged, so the
    normal validation still rejects it with its usual message."""
    return _LOOKUP.get(_key(raw), raw) if isinstance(raw, str) else raw
