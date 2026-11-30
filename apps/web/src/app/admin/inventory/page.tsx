"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { AdminShell } from "@/components/admin-shell";
import { Can } from "@/components/can";
import { Card, Button, Input, Select, Modal, ErrorState, EmptyState } from "@/components/ui";
import { BulkImportModal } from "@/components/bulk-import-modal";
import { apiFetch, ApiError } from "@/lib/api";
import type { InventoryItem } from "@/lib/types";
import {
  INVENTORY_CATEGORIES, INVENTORY_GROUPS, inventoryCategory, inventoryCategoryLabel, inventoryCategoryRank, inventoryGroupOf,
} from "@/lib/taxonomy";
import { clsx } from "clsx";

const isLow = (i: InventoryItem) => Number(i.current_stock) <= Number(i.reorder_level);

export default function InventoryPage() {
  const queryClient = useQueryClient();
  const [modalOpen, setModalOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [category, setCategory] = useState<string>("all");
  const [search, setSearch] = useState("");
  const [lowOnly, setLowOnly] = useState(false);

  const { data, isLoading, error: loadError } = useQuery<InventoryItem[]>({
    queryKey: ["inventory-items"],
    queryFn: () => apiFetch<InventoryItem[]>("/api/v1/inventory/items"),
  });

  const create = useMutation({
    mutationFn: (body: { name: string; category: string; unit: string; reorder_level: string }) =>
      apiFetch("/api/v1/inventory/items", { method: "POST", body: JSON.stringify(body) }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["inventory-items"] });
      queryClient.invalidateQueries({ queryKey: ["inventory-valuation"] });
      setModalOpen(false);
      setError(null);
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Failed to create item"),
  });

  const items = useMemo(() => data ?? [], [data]);
  const counts = useMemo(() => {
    const m = new Map<string, number>();
    for (const i of items) m.set(i.category, (m.get(i.category) ?? 0) + 1);
    return m;
  }, [items]);
  const present = useMemo(() => [...counts.keys()].sort((a, b) => inventoryCategoryRank(a) - inventoryCategoryRank(b)), [counts]);
  const active = category === "all" || counts.has(category) ? category : "all";
  const lowCount = items.filter(isLow).length;

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return items
      .filter((i) => (active === "all" || i.category === active) && (!lowOnly || isLow(i))
        && (!q || i.name.toLowerCase().includes(q) || inventoryCategoryLabel(i.category).toLowerCase().includes(q)))
      .sort((a, b) => inventoryCategoryRank(a.category) - inventoryCategoryRank(b.category) || a.name.localeCompare(b.name));
  }, [items, active, lowOnly, search]);

  // With "All" selected the cards are laid out under their group; a chosen category is just one grid.
  const sections = useMemo(() => {
    if (active !== "all") return [{ title: null as string | null, items: filtered }];
    return INVENTORY_GROUPS
      .map((g) => ({ title: g as string | null, items: filtered.filter((i) => inventoryGroupOf(i.category) === g) }))
      .filter((s) => s.items.length > 0);
  }, [filtered, active]);

  return (
    <AdminShell>
      <div className="mb-4 flex items-center justify-between">
        <div>
          <h1 className="font-display text-2xl text-forest">Inventory</h1>
          <p className="text-sm text-muted">Feed, animal drugs, seeds, fuel and supplies - stock is always the sum of the ledger.</p>
        </div>
        <div className="flex gap-2">
          <Link href="/admin/inventory/valuation">
            <Button variant="ghost">Valuation report</Button>
          </Link>
          <Button variant="ghost" onClick={() => setImportOpen(true)}>Import CSV</Button>
          <Can permission="inventory.adjust"><Button onClick={() => { setError(null); setModalOpen(true); }}>+ New item</Button></Can>
        </div>
      </div>

      {loadError && <ErrorState message={loadError instanceof ApiError ? loadError.message : "Failed to load inventory"} />}
      {isLoading && <p className="text-sm text-muted">Loading…</p>}
      {data && data.length === 0 && (
        <EmptyState title="No inventory items yet" body="Add feed, animal drugs, seeds, fuel or supplies to start tracking stock." />
      )}

      {data && data.length > 0 && (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <div className="w-full sm:w-64">
              <Input className="rounded-full" id="inv-search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search items…" aria-label="Search inventory items" />
            </div>
            <button type="button" onClick={() => setLowOnly((v) => !v)} aria-pressed={lowOnly}
              className={clsx("rounded-full border px-3 py-1 text-xs transition-colors", lowOnly ? "border-clay bg-clay/10 text-clay" : "border-hairline text-muted hover:bg-hairline/40")}>
              Low stock only{lowCount > 0 ? ` (${lowCount})` : ""}
            </button>
            <span className="ml-auto text-xs text-muted">{items.length} {items.length === 1 ? "item" : "items"} · {lowCount} low on stock</span>
          </div>

          <div className="mb-6 flex flex-wrap gap-2" role="tablist" aria-label="Filter by category">
            <Chip active={active === "all"} onClick={() => setCategory("all")} label="All" count={items.length} />
            {present.map((c) => (
              <Chip key={c} active={active === c} onClick={() => setCategory(c)} label={inventoryCategoryLabel(c)} count={counts.get(c) ?? 0} />
            ))}
          </div>

          {filtered.length === 0 && <EmptyState title="Nothing matches" body="Try another category, clear the search, or turn off the low-stock filter." />}

          {sections.map((s) => (
            <section key={s.title ?? "items"} className="mb-8">
              {s.title && (
                <h2 className="mb-3 text-xs font-medium uppercase tracking-wider text-muted">{s.title} <span className="font-normal">· {s.items.length}</span></h2>
              )}
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
                {s.items.map((item) => <ItemCard key={item.id} item={item} />)}
              </div>
            </section>
          ))}
        </>
      )}

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title="New inventory item">
        <ItemForm initialCategory={active !== "all" ? active : "feed"} error={error} pending={create.isPending} onSubmit={(body) => create.mutate(body)} />
      </Modal>

      <BulkImportModal
        open={importOpen}
        onClose={() => setImportOpen(false)}
        endpoint="/api/v1/bulk-import/inventory-items"
        invalidateKeys={[["inventory-items"]]}
      />
    </AdminShell>
  );
}

function Chip({ active, onClick, label, count }: { active: boolean; onClick: () => void; label: string; count: number }) {
  return (
    <button type="button" role="tab" aria-selected={active} onClick={onClick}
      className={clsx("rounded-full border px-3 py-1 text-sm transition-colors",
        active ? "border-forest bg-forest text-paper" : "border-hairline bg-white/60 text-ink hover:bg-hairline/40")}>
      {label} <span className={clsx("text-xs", active ? "text-paper/70" : "text-muted")}>{count}</span>
    </button>
  );
}

function ItemCard({ item }: { item: InventoryItem }) {
  const low = isLow(item);
  return (
    <Link href={`/admin/inventory/${item.id}`}>
      <Card className={clsx("h-full", low && "border-clay/40 bg-clay/5")}>
        <div className="mb-1 flex items-center justify-between">
          <h3 className="font-display text-lg text-forest">{item.name}</h3>
          {low && (
            <span className="rounded-full border border-clay/30 bg-clay/10 px-2 py-0.5 text-xs text-clay">
              Low stock
            </span>
          )}
        </div>
        <p className="text-xs text-muted">{inventoryCategoryLabel(item.category)}</p>
        <p className="mt-3 font-display text-2xl text-ink">
          {item.current_stock} <span className="text-sm font-body text-muted">{item.unit}</span>
        </p>
        <p className="text-xs text-muted">Reorder at {item.reorder_level} {item.unit}</p>
      </Card>
    </Link>
  );
}

function ItemForm({
  onSubmit,
  error,
  pending,
  initialCategory,
}: {
  onSubmit: (body: { name: string; category: string; unit: string; reorder_level: string }) => void;
  error: string | null;
  pending: boolean;
  initialCategory: string;
}) {
  const [name, setName] = useState("");
  const [category, setCategory] = useState<string>(initialCategory);
  const [unit, setUnit] = useState(inventoryCategory(initialCategory)?.unit ?? "kg");
  const [unitTouched, setUnitTouched] = useState(false);
  const [reorderLevel, setReorderLevel] = useState("0");

  const changeCategory = (value: string) => {
    setCategory(value);
    if (!unitTouched) setUnit(inventoryCategory(value)?.unit ?? "kg");   // a sensible unit, until the person types their own
  };

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit({ name, category, unit, reorder_level: reorderLevel });
      }}
      className="space-y-3"
    >
      {error && <ErrorState message={error} />}
      <Input id="item-name" label="Name" required value={name} onChange={(e) => setName(e.target.value)} />
      <div>
        <Select id="item-category" label="Category" value={category} onChange={(e) => changeCategory(e.target.value)}>
          {INVENTORY_GROUPS.map((g) => (
            <optgroup key={g} label={g}>
              {INVENTORY_CATEGORIES.filter((c) => c.group === g).map((c) => (
                <option key={c.value} value={c.value}>{c.label}</option>
              ))}
            </optgroup>
          ))}
        </Select>
        <p className="mt-1 text-xs text-muted">{inventoryCategory(category)?.hint}</p>
      </div>
      <div className="grid grid-cols-2 gap-4">
        <Input id="item-unit" label="Unit" required value={unit} onChange={(e) => { setUnit(e.target.value); setUnitTouched(true); }} placeholder="kg, bag, litre…" />
        <Input
          id="item-reorder"
          label="Reorder level"
          type="number"
          min="0"
          step="0.01"
          value={reorderLevel}
          onChange={(e) => setReorderLevel(e.target.value)}
        />
      </div>
      <Button type="submit" disabled={pending} className="w-full">
        {pending ? "Creating…" : "Create item"}
      </Button>
    </form>
  );
}
