"use client";

import { useRef, useState } from "react";
import { Button, ErrorState, Input, Select, Textarea } from "@/components/ui";
import type { InventoryItem, Supplier } from "@/lib/types";

export interface PoLine {
  key: number; // stable React key, so removing a line never scrambles the others' typed values
  inventory_item_id: string;
  description: string;
  quantity: string;
  unit_cost: string;
  expense_category: string; // Finance category for a line that is not a stock item ("" = other expense)
}

const EXPENSE_CATEGORIES: [string, string][] = [
  ["", "Other expense"], ["maintenance", "Repairs & maintenance"], ["transport", "Transport & delivery"], ["veterinary", "Veterinary"],
  ["labour", "Labour"], ["equipment", "Equipment or machinery"], ["fuel", "Fuel"], ["utilities", "Utilities"], ["feed", "Animal feed (not tracked in stock)"],
  ["seed", "Seed"], ["fertilizer", "Fertilizer"], ["chemicals", "Chemicals"], ["insurance", "Insurance"], ["lease", "Lease or rent"], ["marketing", "Marketing"],
];

const money = (n: number) => `KES ${n.toLocaleString("en-US", { maximumFractionDigits: 2 })}`;
const num = (v: string) => (v.trim() === "" ? NaN : Number(v));
const lineTotal = (l: PoLine) => {
  const q = num(l.quantity);
  const c = num(l.unit_cost);
  return Number.isFinite(q) && Number.isFinite(c) && q > 0 && c >= 0 ? q * c : 0;
};

/**
 * Creates a purchase order in three plain steps: who from, what, and any notes.
 * Each item is its own labelled card (not a row of unlabelled boxes) with a live line total,
 * and the order total is always visible. The data sent to the API is unchanged, plus the
 * optional expected delivery date the API already supported.
 */
/** The values an existing order starts from when the form is used to edit it. */
export interface PoInitial {
  po_number: string;
  supplier_id: string;
  order_date: string;
  expected_delivery_date: string;
  notes: string;
  production_cycle_id: string;
  lines: Omit<PoLine, "key">[];
}

/** What the form hands back on submit (the body of POST when creating, PATCH when editing). */
export interface PoSubmitBody {
  supplier_id: string;
  expected_delivery_date?: string | null;
  notes?: string | null;
  // only sent when editing an existing order:
  po_number?: string;
  order_date?: string | null;
  production_cycle_id?: string | null;
  items: { inventory_item_id?: string; description: string; quantity: string; unit_cost: string; expense_category?: string }[];
}

export function PoForm({
  onSubmit,
  onAddSupplier,
  error,
  pending,
  suppliers,
  suppliersLoading,
  items,
  itemsLoading,
  initial,
  cycles = [],
}: {
  onSubmit: (body: PoSubmitBody) => void;
  onAddSupplier?: () => void;
  /** Present when editing an existing order: the form starts from it, shows the order's number, date and cycle, and a cleared field is sent as null. */
  initial?: PoInitial;
  cycles?: { id: string; name: string }[];
  error: string | null;
  pending: boolean;
  suppliers: Supplier[];
  suppliersLoading: boolean;
  items: InventoryItem[];
  itemsLoading: boolean;
}) {
  const seq = useRef(0);
  const blankLine = (): PoLine => ({ key: ++seq.current, inventory_item_id: "", description: "", quantity: "1", unit_cost: "", expense_category: "" });

  const editing = initial !== undefined;
  const [supplierId, setSupplierId] = useState(initial?.supplier_id ?? "");
  const [expectedDate, setExpectedDate] = useState(initial?.expected_delivery_date ?? "");
  const [notes, setNotes] = useState(initial?.notes ?? "");
  const [poNumber, setPoNumber] = useState(initial?.po_number ?? "");
  const [orderDate, setOrderDate] = useState(initial?.order_date ?? "");
  const [cycleId, setCycleId] = useState(initial?.production_cycle_id ?? "");
  const [lines, setLines] = useState<PoLine[]>(() => (initial && initial.lines.length > 0 ? initial.lines.map((l) => ({ ...l, key: ++seq.current })) : [blankLine()]));

  const sortedItems = [...items].sort((a, b) => a.name.localeCompare(b.name));
  const itemById = (id: string) => items.find((it) => it.id === id);

  const updateLine = (key: number, patch: Partial<PoLine>) =>
    setLines((prev) => prev.map((l) => (l.key === key ? { ...l, ...patch } : l)));

  // Picking an inventory item fills the description for you (unless you've typed your own).
  const pickItem = (line: PoLine, itemId: string) => {
    const previousName = itemById(line.inventory_item_id)?.name ?? "";
    const nextName = itemById(itemId)?.name ?? "";
    const keepTyped = line.description.trim() !== "" && line.description !== previousName;
    updateLine(line.key, { inventory_item_id: itemId, description: keepTyped ? line.description : nextName, expense_category: itemId ? "" : line.expense_category });
  };

  // Spell out what is still missing instead of leaving a silently greyed-out button.
  const problems: string[] = [];
  if (!supplierId) problems.push("choose a supplier");
  if (editing && !poNumber.trim()) problems.push("enter the order number");
  lines.forEach((l, i) => {
    const n = i + 1;
    if (!l.description.trim()) problems.push(`describe item ${n}`);
    if (!(num(l.quantity) > 0)) problems.push(`enter a quantity for item ${n}`);
    if (!(num(l.unit_cost) >= 0)) problems.push(`enter a price for item ${n}`);
  });
  const orderTotal = lines.reduce((sum, l) => sum + lineTotal(l), 0);

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (problems.length > 0) return;
        onSubmit({
          supplier_id: supplierId,
          // creating: leave out what is empty; editing: an emptied field is sent as null so it is really cleared
          expected_delivery_date: expectedDate || (editing ? null : undefined),
          notes: notes.trim() || (editing ? null : undefined),
          ...(editing ? { po_number: poNumber.trim(), order_date: orderDate || null, production_cycle_id: cycleId || null } : {}),
          items: lines.map((l) => ({
            inventory_item_id: l.inventory_item_id || undefined,
            description: l.description.trim(),
            quantity: l.quantity,
            unit_cost: l.unit_cost,
            expense_category: !l.inventory_item_id && l.expense_category ? l.expense_category : undefined,
          })),
        });
      }}
      className="space-y-6"
    >
      <p className="text-sm text-muted">
        {editing
          ? "Change anything on this order. Nothing is added to your stock until the goods are marked as received, and received or paid orders can no longer have their items changed."
          : "Use this to request goods from a supplier. It only creates the order - no stock is added until you mark the goods as received."}
      </p>
      {editing && (
        <section aria-label="Order details" className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Input id="po-number" label="Order number" required maxLength={32} value={poNumber} onChange={(e) => setPoNumber(e.target.value)} />
          <Input id="po-order-date" type="date" label="Order date" value={orderDate} onChange={(e) => setOrderDate(e.target.value)} />
          <Select id="po-cycle" label="Production cycle" value={cycleId} onChange={(e) => setCycleId(e.target.value)}>
            <option value="">None</option>
            {cycles.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </Select>
        </section>
      )}

      {/* 1 - who from */}
      <section aria-labelledby="po-step-1" className="space-y-3">
        <h3 id="po-step-1" className="text-sm font-semibold text-forest">1. Who are you ordering from?</h3>
        {!suppliersLoading && suppliers.length === 0 ? (
          <div className="rounded-md border border-brass/40 bg-brass/10 px-3 py-3 text-sm text-ink">
            You haven&apos;t added a supplier yet.{" "}
            <button type="button" onClick={onAddSupplier} className="font-medium text-forest underline">
              Add a supplier first
            </button>
            , then come back to create the order.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Select id="po-supplier" label="Supplier" required value={supplierId} onChange={(e) => setSupplierId(e.target.value)}>
              <option value="">Select a supplier…</option>
              {suppliers.map((s) => (
                <option key={s.id} value={s.id}>{s.name}</option>
              ))}
            </Select>
            <Input id="po-expected" type="date" label="Expected delivery (optional)" value={expectedDate} onChange={(e) => setExpectedDate(e.target.value)} />
          </div>
        )}
      </section>

      {/* 2 - what */}
      <section aria-labelledby="po-step-2" className="space-y-3">
        <div>
          <h3 id="po-step-2" className="text-sm font-semibold text-forest">2. What are you ordering?</h3>
          <p className="text-xs text-muted">Add one item for each different thing you are buying.</p>
        </div>

        {lines.map((line, i) => {
          const n = i + 1;
          const picked = itemById(line.inventory_item_id);
          const qty = num(line.quantity);
          const priceIsZero = line.unit_cost.trim() !== "" && num(line.unit_cost) === 0; // only warn when 0 was typed on purpose, not on a fresh blank line
          return (
            <div key={line.key} role="group" aria-label={`Item ${n}`} className="rounded-lg border border-hairline bg-white/60 p-4">
              <div className="mb-3 flex items-center justify-between">
                <p className="text-xs font-semibold uppercase tracking-wider text-muted">Item {n}</p>
                {lines.length > 1 && (
                  <button
                    type="button"
                    onClick={() => setLines((prev) => prev.filter((l) => l.key !== line.key))}
                    className="text-xs text-clay hover:underline"
                    aria-label={`Remove item ${n}`}
                  >
                    Remove
                  </button>
                )}
              </div>

              <div className="space-y-3">
                <div>
                  <Select
                    id={`po-item-${line.key}`}
                    label="Inventory item (optional)"
                    value={line.inventory_item_id}
                    onChange={(e) => pickItem(line, e.target.value)}
                  >
                    <option value="">Not an inventory item (e.g. delivery fee, service)</option>
                    {sortedItems.map((it) => (
                      <option key={it.id} value={it.id}>{it.name}</option>
                    ))}
                  </Select>
                  <p className="mt-1 text-xs text-muted">
                    {itemsLoading
                      ? "Loading your inventory…"
                      : picked
                        ? `When received, ${Number.isFinite(qty) && qty > 0 ? `${qty} ${picked.unit}` : "the quantity"} will be added to ${picked.name} (stock now: ${Number(picked.current_stock).toLocaleString("en-US")} ${picked.unit}).`
                        : items.length === 0
                          ? "Tip: add the things you buy under Inventory, and receiving an order will update your stock automatically."
                          : "Pick the inventory item to have its stock updated when this order is received. Leave as is for anything that isn't stocked."}
                  </p>
                </div>

                {!line.inventory_item_id && (
                  <div>
                    <Select id={`po-cat-${line.key}`} label="Record in Finance as" value={line.expense_category} onChange={(e) => updateLine(line.key, { expense_category: e.target.value })}>
                      {EXPENSE_CATEGORIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                    </Select>
                    <p className="mt-1 text-xs text-muted">Booked to Finance as an expense when you mark the order paid. (Stock items are booked when they are used.)</p>
                  </div>
                )}

                <Input
                  id={`po-desc-${line.key}`}
                  label="Description"
                  required
                  maxLength={255}
                  placeholder="e.g. Dairy meal, 70 kg bag"
                  value={line.description}
                  onChange={(e) => updateLine(line.key, { description: e.target.value })}
                />

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <Input
                    id={`po-qty-${line.key}`}
                    label={`Quantity${picked ? ` (${picked.unit})` : ""}`}
                    type="number" inputMode="decimal" min="0.01" step="0.01"
                    value={line.quantity}
                    onChange={(e) => updateLine(line.key, { quantity: e.target.value })}
                  />
                  <Input
                    id={`po-cost-${line.key}`}
                    label="Price per unit (KES)"
                    type="number" inputMode="decimal" min="0" step="0.01" placeholder="0.00"
                    value={line.unit_cost}
                    onChange={(e) => updateLine(line.key, { unit_cost: e.target.value })}
                  />
                  <div>
                    <p className="mb-1 block text-sm font-medium text-ink">Line total</p>
                    <p aria-label={`Total for item ${n}`} className="rounded-md border border-transparent bg-hairline/30 px-3 py-2 text-sm font-medium tabular-nums text-ink">
                      {money(lineTotal(line))}
                    </p>
                  </div>
                </div>
                {priceIsZero && (
                  <p className="text-xs text-brass">The price is 0 - enter what you expect to pay per unit, unless this item is free.</p>
                )}
              </div>
            </div>
          );
        })}

        <Button type="button" variant="ghost" className="text-sm" onClick={() => setLines((prev) => [...prev, blankLine()])}>
          + Add another item
        </Button>

        <div className="flex items-center justify-between rounded-lg bg-forest/5 px-4 py-3" aria-live="polite">
          <span className="text-sm text-muted">{lines.length} item{lines.length === 1 ? "" : "s"}</span>
          <span className="text-sm text-ink">
            Order total <strong data-testid="po-total" className="ml-2 font-display text-lg text-forest tabular-nums">{money(orderTotal)}</strong>
          </span>
        </div>
      </section>

      {/* 3 - notes */}
      <section aria-labelledby="po-step-3" className="space-y-3">
        <h3 id="po-step-3" className="text-sm font-semibold text-forest">3. Anything else?</h3>
        <Textarea
          id="po-notes"
          label="Notes (optional)"
          placeholder="Anything the supplier or your team should know, e.g. delivery instructions"
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
        />
      </section>

      <div className="space-y-2">
        {error && <ErrorState message={error} />}
        {problems.length > 0 && (
          <p className="text-xs text-muted" data-testid="po-problems">Still needed: {problems.join(", ")}.</p>
        )}
        <Button type="submit" disabled={pending || problems.length > 0} className="w-full">
          {editing ? (pending ? "Saving…" : "Save changes") : pending ? "Creating…" : "Create purchase order"}
        </Button>
      </div>
    </form>
  );
}
