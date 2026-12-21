/**
 * Fields the tenant "Edit" screens offer for each entity. Each list mirrors the
 * backend's `*Update` schema (PATCH body) - the contract audit
 * (`python scripts/contract_audit/run.py`) verifies every field name here exists
 * on that schema and that dropdown options match the backend's allowed values.
 *
 * Identity/structural fields are deliberately absent for animals, crops and employees: they can't be changed via
 * PATCH (an animal's species, a crop's type, an employee's hire date...), and
 * moving an animal between locations goes through Movements so history is kept.
 * Assets, stock items and maintenance records are fully editable; where the books or the permanent stock ledger
 * depend on a field the backend refuses the change (409, with the reason) and `lockedWhen` greys the field out up front.
 */
import { ASSET_CATEGORIES, INVENTORY_CATEGORIES } from "./taxonomy";

export type EditFieldType = "text" | "textarea" | "number" | "integer" | "date" | "email" | "select" | "checkbox";

export interface EditField {
  name: string;
  label: string;
  type: EditFieldType;
  /** For type "select": the backend's allowed values. */
  options?: string[];
  /** For type "select": friendlier text for each option value (the value itself is what is sent). */
  optionLabels?: Record<string, string>;
  /** Can't be cleared (the backend column is NOT NULL). */
  required?: boolean;
  hint?: string;
  /** Returns the reason this field can't be changed for this record (it is then shown disabled with that reason), or null. */
  lockedWhen?: (record: Record<string, unknown>) => string | null;
}

export interface EditConfig {
  noun: string;
  path: (id: string) => string;
  fields: EditField[];
}

const ASSET_TYPES = ASSET_CATEGORIES.flatMap((c) => c.types);
const assetFrozen = (r: Record<string, unknown>) => (r.status === "disposed" ? "Frozen: this asset has been disposed of." : null);
const assetBooked = (r: Record<string, unknown>) => assetFrozen(r) ?? (r.purchase_recorded_at ? "Locked: the purchase is already in Finance." : null);

export const EDIT_CONFIGS = {
  livestock: {
    noun: "animal",
    path: (id) => `/api/v1/livestock/${id}`,
    fields: [
      { name: "name", label: "Name", type: "text" },
      { name: "ear_tag", label: "Ear tag", type: "text" },
      { name: "rfid", label: "RFID", type: "text" },
      { name: "breed", label: "Breed", type: "text" },
      { name: "category", label: "Category", type: "text" },
      { name: "health_status", label: "Health status", type: "text", hint: "e.g. healthy, under treatment" },
      { name: "reproductive_status", label: "Reproductive status", type: "text" },
      { name: "current_value", label: "Current value (KES)", type: "number" },
      { name: "expected_sale_price", label: "Expected sale price (KES)", type: "number" },
      { name: "target_weight", label: "Target weight (kg)", type: "number" },
      { name: "notes", label: "Notes", type: "textarea" },
    ],
  },
  crops: {
    noun: "planting",
    path: (id) => `/api/v1/crops/${id}`,
    fields: [
      { name: "variety", label: "Variety", type: "text" },
      { name: "health_status", label: "Health status", type: "text" },
      { name: "current_value", label: "Current value (KES)", type: "number" },
      { name: "expected_yield", label: "Expected yield", type: "number" },
      { name: "yield_unit", label: "Yield unit", type: "text", hint: "e.g. kg, bags, crates" },
      { name: "expected_harvest_date", label: "Expected harvest date", type: "date" },
      { name: "notes", label: "Notes", type: "textarea" },
    ],
  },
  assets: {
    noun: "asset",
    path: (id) => `/api/v1/assets/${id}`,
    fields: [
      { name: "asset_number", label: "Asset number", type: "text", required: true, hint: "Must be unique." },
      { name: "name", label: "Name", type: "text", required: true },
      { name: "asset_type", label: "Type", type: "select", options: [
        "land_parcel", "fence", "road", "drainage", "building", "feedlot_pen", "livestock_shed", "feed_alley", "handling_race", "hay_store", "silage_bunker",
        "workshop_building", "borehole", "pump", "water_tank", "pipeline", "irrigation_equipment", "water_trough", "water_system", "tractor", "pickup",
        "truck", "trailer", "vehicle", "tmr_mixer", "forage_harvester", "baler", "mower", "plough", "sprayer", "milking_equipment", "machinery",
        "cattle_crush", "weigh_scale", "hurdles", "loading_ramp", "generator", "solar_system", "battery", "electrical_installation", "tool", "welder",
        "compressor", "power_tool", "computer", "printer", "cctv", "other",
      ], optionLabels: Object.fromEntries(ASSET_TYPES.map((t) => [t.value, t.label])), required: true },
      { name: "serial_number", label: "Serial number", type: "text" },
      { name: "condition", label: "Condition", type: "select", options: ["excellent", "good", "fair", "poor", "out_of_service"], required: true },
      { name: "status", label: "Status", type: "select", options: ["in_use", "in_storage", "under_maintenance", "disposed"], required: true },
      { name: "acquisition_date", label: "Acquisition date", type: "date", lockedWhen: assetBooked },
      { name: "acquisition_cost", label: "Acquisition cost (KES)", type: "number", lockedWhen: assetBooked },
      { name: "useful_life_years", label: "Useful life (years)", type: "integer", lockedWhen: assetFrozen },
      { name: "salvage_value", label: "Salvage value (KES)", type: "number", lockedWhen: assetFrozen },
      { name: "warranty_expiry", label: "Warranty expiry", type: "date" },
      { name: "notes", label: "Notes", type: "textarea" },
    ],
  },
  employees: {
    noun: "employee",
    path: (id) => `/api/v1/employees/${id}`,
    fields: [
      { name: "full_name", label: "Full name", type: "text", required: true },
      { name: "phone", label: "Phone", type: "text" },
      { name: "email", label: "Email", type: "email" },
      { name: "department", label: "Department", type: "text" },
      { name: "job_title", label: "Job title", type: "text" },
      { name: "employment_type", label: "Employment type", type: "select", options: ["full_time", "part_time", "casual", "contract"], required: true },
      { name: "notes", label: "Notes", type: "textarea" },
    ],
  },
  suppliers: {
    noun: "supplier",
    path: (id) => `/api/v1/procurement/suppliers/${id}`,
    fields: [
      { name: "name", label: "Name", type: "text", required: true },
      { name: "contact_person", label: "Contact person", type: "text" },
      { name: "phone", label: "Phone", type: "text" },
      { name: "email", label: "Email", type: "email" },
      { name: "address", label: "Address", type: "text" },
      { name: "tax_pin", label: "Tax PIN", type: "text" },
      { name: "products_supplied", label: "Products supplied", type: "textarea" },
      { name: "payment_terms", label: "Payment terms", type: "text" },
      { name: "is_active", label: "Active supplier", type: "checkbox" },
      { name: "notes", label: "Notes", type: "textarea" },
    ],
  },
} satisfies Record<string, EditConfig>;

/**
 * Edit forms that exist only in the tenant app. They are kept apart from EDIT_CONFIGS on purpose: every entry in EDIT_CONFIGS is
 * mirrored by a platform-console module (see platform-modules.ts), and these have no platform counterpart - a maintenance record is
 * only ever reached through its asset, a purchase order is edited in the tenant's procurement screens, and a superadmin reaches
 * inventory through the tenant workspace (that module's `workspaceMenu`).
 */
export const RECORD_EDIT_CONFIGS = {
  maintenance: {
    noun: "maintenance record",
    // The id here is "<asset id>:<record id>" because a record is only ever reached through its asset.
    path: (id) => `/api/v1/assets/${id.split(":")[0]}/maintenance/${id.split(":")[1]}`,
    fields: [
      { name: "maintenance_type", label: "Type", type: "select", options: ["service", "repair", "inspection"], required: true },
      { name: "maintenance_date", label: "Date", type: "date", required: true },
      { name: "description", label: "Description", type: "text", required: true },
      { name: "cost", label: "Cost (KES)", type: "number" },
      { name: "performed_by", label: "Done by", type: "text" },
      { name: "next_due_date", label: "Next due", type: "date" },
    ],
  },
  inventory: {
    noun: "stock item",
    path: (id) => `/api/v1/inventory/items/${id}`,
    fields: [
      { name: "name", label: "Name", type: "text", required: true },
      { name: "category", label: "Category", type: "select", options: [
        "feed", "feed_additive", "medicine", "vaccine", "vet_supply", "seed", "fertilizer", "agrochemical", "fuel", "spare_part", "cleaning", "packaging",
        "supply", "equipment", "consumable",
      ], optionLabels: Object.fromEntries(INVENTORY_CATEGORIES.map((c) => [c.value, c.label])), required: true,
        hint: "Once its use has been booked to Finance, only a category that books the same way is accepted." },
      { name: "unit", label: "Unit", type: "text", required: true, hint: "Locked once the item has stock movements.",
        lockedWhen: (r) => (r.has_movements ? "Locked: this item already has stock movements recorded in this unit." : null) },
      { name: "reorder_level", label: "Reorder level", type: "number", required: true },
      { name: "allow_negative_stock", label: "Allow stock to go below zero", type: "checkbox" },
      { name: "notes", label: "Notes", type: "textarea" },
    ],
  },
  // The header-only form for an order that has been received or paid (or closed): its lines, supplier and number are what the
  // stock and Finance entries were written from, so they are edited only before receipt (the purchase order screen uses the full form then).
  purchaseOrders: {
    noun: "purchase order",
    path: (id) => `/api/v1/procurement/purchase-orders/${id}`,
    fields: [
      { name: "notes", label: "Notes", type: "textarea" },
      { name: "order_date", label: "Order date", type: "date" },
      { name: "expected_delivery_date", label: "Expected delivery", type: "date" },
      { name: "payment_method", label: "Payment method", type: "select", options: ["bank", "mobile_money", "cash", "cheque"],
        optionLabels: { bank: "Bank transfer", mobile_money: "Mobile money (M-Pesa)", cash: "Cash", cheque: "Cheque" },
        lockedWhen: (r) => (r.status !== "paid" ? "Only set once the order is paid." : null) },
      { name: "payment_reference", label: "Payment reference", type: "text", lockedWhen: (r) => (r.status !== "paid" ? "Only set once the order is paid." : null) },
      { name: "paid_on", label: "Payment date", type: "date",
        lockedWhen: (r) => (r.status !== "paid" ? "Only set once the order is paid." : r.finance_recorded ? "Locked: the payment is already in Finance." : null) },
    ],
  },
} satisfies Record<string, EditConfig>;

export type EditEntity = keyof typeof EDIT_CONFIGS;
/** Everything the shared edit modal can open: the platform-mirrored forms plus the tenant-only ones above. */
export type ModalEditEntity = EditEntity | keyof typeof RECORD_EDIT_CONFIGS;
export const MODAL_EDIT_CONFIGS: Record<ModalEditEntity, EditConfig> = { ...EDIT_CONFIGS, ...RECORD_EDIT_CONFIGS };

/**
 * Turns the edited form into a PATCH body containing ONLY what changed:
 * blank clears an optional field (null), numbers are sent as numbers, and a
 * cleared required field is reported instead of being sent.
 * Returns `{ patch, error }` - pure, so it can be unit-tested.
 */
export function buildPatch(
  fields: EditField[],
  initial: Record<string, string | boolean>,
  current: Record<string, string | boolean>,
): { patch: Record<string, unknown>; error: string | null } {
  const patch: Record<string, unknown> = {};
  for (const f of fields) {
    const before = initial[f.name];
    const after = current[f.name];
    if (after === before) continue;
    if (f.type === "checkbox") {
      patch[f.name] = Boolean(after);
      continue;
    }
    const text = String(after).trim();
    if (text === "") {
      if (f.required) return { patch: {}, error: `${f.label} can't be empty.` };
      patch[f.name] = null;
    } else if (f.type === "number") {
      const n = Number(text);
      if (!Number.isFinite(n)) return { patch: {}, error: `${f.label} must be a number.` };
      patch[f.name] = n;
    } else if (f.type === "integer") {
      const n = Number(text);
      if (!Number.isInteger(n)) return { patch: {}, error: `${f.label} must be a whole number.` };
      patch[f.name] = n;
    } else {
      patch[f.name] = text;
    }
  }
  return { patch, error: null };
}

/** Form state for the modal: every field as an editable string (checkbox as boolean). */
export function toFormValues(fields: EditField[], source: Record<string, unknown>): Record<string, string | boolean> {
  return Object.fromEntries(
    fields.map((f) => [f.name, f.type === "checkbox" ? Boolean(source[f.name]) : source[f.name] == null ? "" : String(source[f.name])]),
  );
}
