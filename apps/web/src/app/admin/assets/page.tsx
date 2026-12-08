"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { AdminShell } from "@/components/admin-shell";
import { Card, Button, Input, Select, Modal, ErrorState, EmptyState, StatusBadge } from "@/components/ui";
import { apiFetch, ApiError } from "@/lib/api";
import type { Asset } from "@/lib/types";
import { ASSET_CATEGORIES, NO_DEPRECIATION_TYPES, assetCategoryLabel, assetCategoryOfType, assetTypeLabel } from "@/lib/taxonomy";
import { clsx } from "clsx";

const STATUSES = ["in_use", "in_storage", "under_maintenance", "for_sale", "reserved", "disposed"] as const;
const categoryOf = (a: Asset) => a.category ?? assetCategoryOfType(a.asset_type);
const categoryRank = (value: string) => {
  const i = ASSET_CATEGORIES.findIndex((c) => c.value === value);
  return i === -1 ? ASSET_CATEGORIES.length : i;
};
const kes = (n: number) => `KES ${Math.round(n).toLocaleString()}`;

export default function AssetsPage() {
  const queryClient = useQueryClient();
  const [modalOpen, setModalOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [category, setCategory] = useState<string>("all");
  const [status, setStatus] = useState<string>("all");
  const [search, setSearch] = useState("");

  const { data, isLoading, error: loadError } = useQuery<Asset[]>({
    queryKey: ["assets"],
    queryFn: () => apiFetch<Asset[]>("/api/v1/assets"),
  });

  const create = useMutation({
    mutationFn: (body: {
      name: string; asset_type: string; acquisition_date?: string; acquisition_cost?: string;
      useful_life_years?: number; salvage_value?: string; record_in_finance?: boolean;
    }) => apiFetch("/api/v1/assets", { method: "POST", body: JSON.stringify(body) }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["assets"] });
      setModalOpen(false);
      setError(null);
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Failed to create asset"),
  });

  const assets = useMemo(() => data ?? [], [data]);
  const counts = useMemo(() => {
    const m = new Map<string, number>();
    for (const a of assets) m.set(categoryOf(a), (m.get(categoryOf(a)) ?? 0) + 1);
    return m;
  }, [assets]);
  const present = useMemo(() => [...counts.keys()].sort((a, b) => categoryRank(a) - categoryRank(b)), [counts]);
  const active = category === "all" || counts.has(category) ? category : "all";

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return assets
      .filter((a) => (active === "all" || categoryOf(a) === active) && (status === "all" || a.status === status)
        && (!q || a.name.toLowerCase().includes(q) || a.asset_number.toLowerCase().includes(q)
          || (a.serial_number ?? "").toLowerCase().includes(q) || assetTypeLabel(a.asset_type).toLowerCase().includes(q)))
      .sort((a, b) => categoryRank(categoryOf(a)) - categoryRank(categoryOf(b)) || a.name.localeCompare(b.name));
  }, [assets, active, status, search]);

  // With "All" selected the cards sit under their category, each with its own count and value.
  const sections = useMemo(() => {
    if (active !== "all") return [{ key: active, title: null as string | null, items: filtered }];
    return present
      .map((c) => ({ key: c, title: assetCategoryLabel(c) as string | null, items: filtered.filter((a) => categoryOf(a) === c) }))
      .filter((s) => s.items.length > 0);
  }, [filtered, active, present]);

  const valueOf = (list: Asset[]) => list.reduce((sum, a) => sum + (a.current_value ? Number(a.current_value) : 0), 0);
  const underMaintenance = assets.filter((a) => a.status === "under_maintenance").length;

  return (
    <AdminShell>
      <div className="mb-6 flex items-center justify-between">
        <div>
          <h1 className="font-display text-2xl text-forest">Assets</h1>
          <p className="text-sm text-muted">Land, buildings, machinery and equipment - depreciation is computed automatically.</p>
        </div>
        <Button onClick={() => { setError(null); setModalOpen(true); }}>+ New asset</Button>
      </div>

      {loadError && <ErrorState message={loadError instanceof ApiError ? loadError.message : "Failed to load assets"} />}
      {isLoading && <p className="text-sm text-muted">Loading…</p>}
      {data && data.length === 0 && (
        <EmptyState title="No assets yet" body="Track land, buildings, vehicles, machinery and equipment here." />
      )}

      {data && data.length > 0 && (
        <>
          <div className="mb-4 grid grid-cols-3 gap-3">
            <Stat label="Assets" value={String(assets.length)} />
            <Stat label="Current value" value={kes(valueOf(assets))} />
            <Stat label="Under maintenance" value={String(underMaintenance)} />
          </div>

          <div className="mb-4 flex flex-wrap items-center gap-2">
            <div className="w-full sm:w-64">
              <Input id="asset-search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search name, number, serial…" aria-label="Search assets" />
            </div>
            <div className="w-44">
              <Select id="asset-status-filter" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Filter by status">
                <option value="all">All statuses</option>
                {STATUSES.map((s) => <option key={s} value={s}>{s.replace(/_/g, " ")}</option>)}
              </Select>
            </div>
          </div>

          <div className="mb-6 flex flex-wrap gap-2" role="tablist" aria-label="Filter by category">
            <Chip active={active === "all"} onClick={() => setCategory("all")} label="All" count={assets.length} />
            {present.map((c) => (
              <Chip key={c} active={active === c} onClick={() => setCategory(c)} label={assetCategoryLabel(c)} count={counts.get(c) ?? 0} />
            ))}
          </div>

          {filtered.length === 0 && <EmptyState title="Nothing matches" body="Try another category or status, or clear the search." />}

          {sections.map((s) => (
            <section key={s.key} className="mb-8">
              {s.title && (
                <h2 className="mb-3 flex items-baseline justify-between text-xs font-medium uppercase tracking-wider text-muted">
                  <span>{s.title} <span className="font-normal">· {s.items.length}</span></span>
                  {valueOf(s.items) > 0 && <span className="font-normal normal-case tracking-normal">{kes(valueOf(s.items))}</span>}
                </h2>
              )}
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
                {s.items.map((a) => (
                  <Link key={a.id} href={`/admin/assets/${a.id}`}>
                    <Card className="h-full">
                      <div className="mb-1 flex items-center justify-between">
                        <h3 className="font-display text-lg text-forest">{a.name}</h3>
                        <StatusBadge status={a.status} />
                      </div>
                      <p className="text-xs text-muted">{assetTypeLabel(a.asset_type)}</p>
                      <p className="mt-3 font-display text-xl text-ink">
                        {a.current_value ? `KES ${Number(a.current_value).toLocaleString()}` : "Value unknown"}
                      </p>
                      <p className="text-xs text-muted">{a.asset_number}</p>
                    </Card>
                  </Link>
                ))}
              </div>
            </section>
          ))}
        </>
      )}

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title="New asset">
        <AssetForm initialCategory={active !== "all" ? active : ASSET_CATEGORIES[0].value} error={error} pending={create.isPending} onSubmit={(b) => create.mutate(b)} />
      </Modal>
    </AdminShell>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-hairline bg-white/60 px-4 py-3">
      <p className="text-xs uppercase tracking-wider text-muted">{label}</p>
      <p className="font-display text-xl text-forest">{value}</p>
    </div>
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

function AssetForm({
  onSubmit,
  error,
  pending,
  initialCategory,
}: {
  onSubmit: (body: {
    name: string; asset_type: string; acquisition_date?: string; acquisition_cost?: string;
    useful_life_years?: number; salvage_value?: string; record_in_finance?: boolean;
  }) => void;
  error: string | null;
  pending: boolean;
  initialCategory: string;
}) {
  const firstCategory = ASSET_CATEGORIES.find((c) => c.value === initialCategory) ?? ASSET_CATEGORIES[0];
  const [name, setName] = useState("");
  const [category, setCategory] = useState<string>(firstCategory.value);
  const [assetType, setAssetType] = useState<string>(firstCategory.types[0].value);
  const [acquisitionDate, setAcquisitionDate] = useState("");
  const [acquisitionCost, setAcquisitionCost] = useState("");
  const [usefulLife, setUsefulLife] = useState("");
  const [salvageValue, setSalvageValue] = useState("");
  const [recordInFinance, setRecordInFinance] = useState(false);

  const types = ASSET_CATEGORIES.find((c) => c.value === category)?.types ?? [];
  const depreciates = !NO_DEPRECIATION_TYPES.includes(assetType);
  const changeCategory = (value: string) => {
    setCategory(value);
    setAssetType(ASSET_CATEGORIES.find((c) => c.value === value)?.types[0].value ?? "other");   // first type of the new category
  };

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit({
          name, asset_type: assetType,
          acquisition_date: acquisitionDate || undefined,
          acquisition_cost: acquisitionCost || undefined,
          useful_life_years: depreciates && usefulLife ? Number(usefulLife) : undefined,
          salvage_value: depreciates && salvageValue ? salvageValue : undefined,
          record_in_finance: recordInFinance && Number(acquisitionCost) > 0 ? true : undefined,
        });
      }}
      className="space-y-3"
    >
      {error && <ErrorState message={error} />}
      <Input id="asset-name" label="Name" required value={name} onChange={(e) => setName(e.target.value)} />
      <div className="grid grid-cols-2 gap-4">
        <Select id="asset-category" label="Category" value={category} onChange={(e) => changeCategory(e.target.value)}>
          {ASSET_CATEGORIES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
        </Select>
        <Select id="asset-type" label="Type" value={assetType} onChange={(e) => setAssetType(e.target.value)}>
          {types.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
        </Select>
      </div>
      <Input id="asset-acq-date" label="Acquisition date" type="date" value={acquisitionDate} onChange={(e) => setAcquisitionDate(e.target.value)} />
      <Input
        id="asset-cost" label="Acquisition cost" type="number" min="0" step="0.01"
        value={acquisitionCost} onChange={(e) => setAcquisitionCost(e.target.value)}
      />
      {Number(acquisitionCost) > 0 && (
        <label className="flex items-start gap-2 rounded-md bg-hairline/30 px-3 py-2 text-sm text-ink">
          <input type="checkbox" className="mt-1" checked={recordInFinance} onChange={(e) => setRecordInFinance(e.target.checked)} />
          <span>
            Record this purchase in Finance as an expense (Equipment)
            <span className="block text-xs text-muted">Leave it off if the purchase is already in Finance, for example it was bought on a purchase order, or you track it elsewhere. You can also do it later from the asset&apos;s page.</span>
          </span>
        </label>
      )}
      {depreciates ? (
        <>
          <div className="grid grid-cols-2 gap-4">
            <Input
              id="asset-life" label="Useful life (years)" type="number" min="1"
              value={usefulLife} onChange={(e) => setUsefulLife(e.target.value)}
            />
            <Input
              id="asset-salvage" label="Salvage value" type="number" min="0" step="0.01"
              value={salvageValue} onChange={(e) => setSalvageValue(e.target.value)}
            />
          </div>
          <p className="text-xs text-muted">
            Leave acquisition cost / useful life blank to skip depreciation tracking for this asset.
          </p>
        </>
      ) : (
        <p className="text-xs text-muted">Land is not depreciated, so its value stays at the acquisition cost.</p>
      )}
      <Button type="submit" disabled={pending} className="w-full">
        {pending ? "Creating…" : "Create asset"}
      </Button>
    </form>
  );
}
