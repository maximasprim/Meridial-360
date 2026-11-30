// Categories for Inventory and Assets: the labels, the grouping and the examples shown in the forms.
// The stored values must match apps/api/app/modules/inventory/taxonomy.py and apps/api/app/modules/assets/taxonomy.py
// (the API rejects anything else). "medicine" is shown as "Animal drugs" but is still stored as "medicine".

export const humanize = (v: string): string => v.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

// ------------------------------------------------------------------------------------------------ inventory
export const INVENTORY_GROUPS = ["Animal health & nutrition", "Crops & land", "Operations", "General"] as const;

export interface InventoryCategory { value: string; label: string; group: (typeof INVENTORY_GROUPS)[number]; hint: string; unit: string }

export const INVENTORY_CATEGORIES: InventoryCategory[] = [
  { value: "feed", label: "Animal feed", group: "Animal health & nutrition", hint: "Hay, silage, dairy meal, maize germ, TMR ingredients", unit: "kg" },
  { value: "feed_additive", label: "Feed additives & minerals", group: "Animal health & nutrition", hint: "Mineral licks, premixes, buffers, binders, molasses", unit: "kg" },
  { value: "medicine", label: "Animal drugs", group: "Animal health & nutrition", hint: "Antibiotics, dewormers, acaricides, vitamins, anti-inflammatories", unit: "bottle" },
  { value: "vaccine", label: "Vaccines", group: "Animal health & nutrition", hint: "FMD, LSD, anthrax, brucellosis and other vaccines", unit: "vial" },
  { value: "vet_supply", label: "Vet & animal-care supplies", group: "Animal health & nutrition", hint: "Syringes, needles, gloves, ear tags, hoof-care items", unit: "pack" },
  { value: "seed", label: "Seeds & planting material", group: "Crops & land", hint: "Maize, sorghum, grass and legume seed, seedlings", unit: "kg" },
  { value: "fertilizer", label: "Fertilizers", group: "Crops & land", hint: "DAP, CAN, urea, manure, foliar feeds", unit: "bag" },
  { value: "agrochemical", label: "Pesticides & herbicides", group: "Crops & land", hint: "Herbicides, insecticides, fungicides", unit: "L" },
  { value: "fuel", label: "Fuel & lubricants", group: "Operations", hint: "Diesel, petrol, engine oil, grease, hydraulic oil", unit: "L" },
  { value: "spare_part", label: "Spare parts", group: "Operations", hint: "Filters, belts, tyres, batteries, pump and machine parts", unit: "pcs" },
  { value: "cleaning", label: "Cleaning & disinfectants", group: "Operations", hint: "Disinfectants, footbath chemicals, detergents, sanitisers", unit: "L" },
  { value: "packaging", label: "Bedding & packaging", group: "Operations", hint: "Bedding, sacks, bags, twine, wrap, crates", unit: "pack" },
  { value: "supply", label: "General supplies", group: "General", hint: "Anything used on the farm that fits no other category", unit: "unit" },
  { value: "equipment", label: "Tools & small equipment", group: "General", hint: "Hand tools, buckets, hoses, small gear that is not an asset", unit: "unit" },
  { value: "consumable", label: "Other consumables", group: "General", hint: "Stationery, protective clothing, one-off items", unit: "unit" },
];

export const inventoryCategory = (value: string): InventoryCategory | undefined => INVENTORY_CATEGORIES.find((c) => c.value === value);
export const inventoryCategoryLabel = (value: string): string => inventoryCategory(value)?.label ?? humanize(value);
/** Position of a category in the list above, so items sort by category in a stable, sensible order. */
export const inventoryCategoryRank = (value: string): number => {
  const i = INVENTORY_CATEGORIES.findIndex((c) => c.value === value);
  return i === -1 ? INVENTORY_CATEGORIES.length : i;
};
export const inventoryGroupOf = (value: string): string => inventoryCategory(value)?.group ?? "General";

// ------------------------------------------------------------------------------------------------ assets
export interface AssetCategory { value: string; label: string; types: { value: string; label: string }[] }

export const ASSET_CATEGORIES: AssetCategory[] = [
  { value: "land", label: "Land & land improvements", types: [
    { value: "land_parcel", label: "Land parcel" }, { value: "fence", label: "Fencing" }, { value: "road", label: "Internal road" },
    { value: "drainage", label: "Drainage & erosion control" } ] },
  { value: "buildings", label: "Buildings & livestock structures", types: [
    { value: "building", label: "Building" }, { value: "feedlot_pen", label: "Feedlot pen" }, { value: "livestock_shed", label: "Livestock shed" },
    { value: "feed_alley", label: "Feed alley" }, { value: "handling_race", label: "Handling race" }, { value: "hay_store", label: "Hay / feed store" },
    { value: "silage_bunker", label: "Silage bunker" }, { value: "workshop_building", label: "Workshop" } ] },
  { value: "water", label: "Water & irrigation", types: [
    { value: "borehole", label: "Borehole" }, { value: "pump", label: "Pump" }, { value: "water_tank", label: "Tank / reservoir" },
    { value: "pipeline", label: "Pipeline" }, { value: "irrigation_equipment", label: "Irrigation equipment" },
    { value: "water_trough", label: "Watering trough" }, { value: "water_system", label: "Water system" } ] },
  { value: "vehicles", label: "Vehicles & tractors", types: [
    { value: "tractor", label: "Tractor" }, { value: "pickup", label: "Pickup" }, { value: "truck", label: "Truck" },
    { value: "trailer", label: "Transport trailer" }, { value: "vehicle", label: "Other vehicle" } ] },
  { value: "machinery", label: "Farm machinery & implements", types: [
    { value: "tmr_mixer", label: "TMR mixer" }, { value: "forage_harvester", label: "Forage harvester" }, { value: "baler", label: "Baler" },
    { value: "mower", label: "Mower" }, { value: "plough", label: "Plough / disc plough" }, { value: "sprayer", label: "Sprayer" },
    { value: "milking_equipment", label: "Milking equipment" }, { value: "machinery", label: "Other machinery" } ] },
  { value: "handling", label: "Livestock handling & weighing", types: [
    { value: "cattle_crush", label: "Cattle crush" }, { value: "weigh_scale", label: "Weigh scale" },
    { value: "hurdles", label: "Portable hurdles" }, { value: "loading_ramp", label: "Loading ramp" } ] },
  { value: "power", label: "Power & utilities", types: [
    { value: "generator", label: "Generator" }, { value: "solar_system", label: "Solar system" }, { value: "battery", label: "Batteries" },
    { value: "electrical_installation", label: "Electrical installation" } ] },
  { value: "workshop_it", label: "Workshop, office & IT", types: [
    { value: "tool", label: "Tools" }, { value: "welder", label: "Welder" }, { value: "compressor", label: "Compressor" },
    { value: "power_tool", label: "Power tools" }, { value: "computer", label: "Computer" }, { value: "printer", label: "Printer" },
    { value: "cctv", label: "CCTV equipment" } ] },
  { value: "other_assets", label: "Other assets", types: [{ value: "other", label: "Other" }] },
];

export const assetCategoryOfType = (type: string): string =>
  ASSET_CATEGORIES.find((c) => c.types.some((t) => t.value === type))?.value ?? "other_assets";
export const assetCategoryLabel = (value: string): string => ASSET_CATEGORIES.find((c) => c.value === value)?.label ?? humanize(value);
export const assetTypeLabel = (type: string): string =>
  ASSET_CATEGORIES.flatMap((c) => c.types).find((t) => t.value === type)?.label ?? humanize(type);
/** Land is not depreciated, so the form does not ask for a useful life or salvage value for it. */
export const NO_DEPRECIATION_TYPES = ["land_parcel"];
