"use client";

import { useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { AdminShell } from "@/components/admin-shell";
import { ConfirmDeleteModal } from "@/components/confirm-delete-modal";
import { EditEntityModal } from "@/components/edit-entity-modal";
import { PencilIcon, TrashIcon } from "@/components/row-icons";
import { useCan } from "@/lib/use-auth";
import { Card, StatusBadge, ErrorState, Button, Input, Select, Modal } from "@/components/ui";
import { apiFetch, ApiError } from "@/lib/api";
import type { AssetDetail, MaintenanceRecord } from "@/lib/types";
import { assetCategoryLabel, assetCategoryOfType, assetTypeLabel } from "@/lib/taxonomy";
import { formatDate } from "@/lib/format";

const MAINTENANCE_TYPES = ["service", "repair", "inspection"] as const;
const DISPOSAL_LABEL: Record<string, string> = { sold: "Sold", scrapped: "Scrapped", donated: "Donated", lost: "Lost or stolen" };
const kes = (n: string | number) => `KES ${Number(n).toLocaleString()}`;

export default function AssetDetailPage() {
  const { id } = useParams<{ id: string }>();
  const queryClient = useQueryClient();
  const [editOpen, setEditOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [editRecord, setEditRecord] = useState<MaintenanceRecord | null>(null);
  const [deleteRecord, setDeleteRecord] = useState<MaintenanceRecord | null>(null);
  const router = useRouter();
  const can = useCan();
  const [maintenanceType, setMaintenanceType] = useState<string>(MAINTENANCE_TYPES[0]);
  const [maintenanceDate, setMaintenanceDate] = useState("");
  const [description, setDescription] = useState("");
  const [cost, setCost] = useState("");
  const [error, setError] = useState<string | null>(null);
  // Putting an asset up for sale, and disposing of it
  const [disposeOpen, setDisposeOpen] = useState(false);
  const [method, setMethod] = useState("sold");
  const [disposedOn, setDisposedOn] = useState("");
  const [proceeds, setProceeds] = useState("");
  const [disposeNotes, setDisposeNotes] = useState("");
  const [disposeError, setDisposeError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const today = new Date().toLocaleDateString("en-CA");   // yyyy-mm-dd

  const assetQuery = useQuery<AssetDetail>({
    queryKey: ["asset", id],
    queryFn: () => apiFetch<AssetDetail>(`/api/v1/assets/${id}`),
  });

  const addRecord = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/assets/${id}/maintenance`, {
        method: "POST",
        body: JSON.stringify({
          maintenance_type: maintenanceType, maintenance_date: maintenanceDate,
          description, cost: cost || undefined,
        }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["asset", id] });
      queryClient.invalidateQueries({ queryKey: ["assets"] });
      setMaintenanceDate("");
      setDescription("");
      setCost("");
      setError(null);
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Failed to add maintenance record"),
  });

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["asset", id] });
    for (const key of ["assets", "listings", "finance"]) queryClient.invalidateQueries({ queryKey: [key] });
  };
  const setStatus = useMutation({
    mutationFn: (status: string) => apiFetch(`/api/v1/assets/${id}`, { method: "PATCH", body: JSON.stringify({ status }) }),
    onSuccess: () => { setActionError(null); refresh(); },
    onError: (err) => setActionError(err instanceof ApiError ? err.message : "Could not change the status"),
  });
  const recordPurchase = useMutation({
    mutationFn: () => apiFetch(`/api/v1/assets/${id}/record-purchase`, { method: "POST" }),
    onSuccess: () => { setActionError(null); refresh(); },
    onError: (err) => setActionError(err instanceof ApiError ? err.message : "Could not record the purchase in Finance"),
  });
  const dispose = useMutation({
    mutationFn: () => apiFetch(`/api/v1/assets/${id}/dispose`, {
      method: "POST",
      body: JSON.stringify({
        method, disposed_on: disposedOn || undefined, proceeds: method === "sold" ? proceeds : undefined, notes: disposeNotes || undefined,
      }),
    }),
    onSuccess: () => { setDisposeOpen(false); setDisposeError(null); setProceeds(""); setDisposeNotes(""); setDisposedOn(""); refresh(); },
    onError: (err) => setDisposeError(err instanceof ApiError ? err.message : "Could not dispose of the asset"),
  });

  if (assetQuery.error) {
    return (
      <AdminShell>
        <ErrorState message={assetQuery.error instanceof ApiError ? assetQuery.error.message : "Failed to load asset"} />
      </AdminShell>
    );
  }
  if (!assetQuery.data) {
    return (
      <AdminShell>
        <p className="text-sm text-muted">Loading…</p>
      </AdminShell>
    );
  }

  const asset = assetQuery.data;
  const bookValue = asset.current_value ? Number(asset.current_value) : null;
  const expectedGainLoss = method === "sold" && proceeds && bookValue !== null ? Number(proceeds) - bookValue : null;

  return (
    <AdminShell>
      <Modal open={disposeOpen} onClose={() => setDisposeOpen(false)} title="Dispose of this asset">
        <form onSubmit={(e) => { e.preventDefault(); setDisposeError(null); dispose.mutate(); }} className="space-y-3">
          {disposeError && <ErrorState message={disposeError} />}
          <Select id="dispose-method" label="How is it leaving the farm?" value={method} onChange={(e) => setMethod(e.target.value)}>
            {Object.entries(DISPOSAL_LABEL).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </Select>
          <Input id="dispose-date" label="Date (leave empty for today)" type="date" max={today} value={disposedOn} onChange={(e) => setDisposedOn(e.target.value)} />
          {method === "sold" && (
            <Input id="dispose-proceeds" label="Sale price (KES)" type="number" min="0.01" step="0.01" required value={proceeds} onChange={(e) => setProceeds(e.target.value)} />
          )}
          <Input id="dispose-notes" label="Notes (optional)" maxLength={255} value={disposeNotes} onChange={(e) => setDisposeNotes(e.target.value)} />
          <p className="text-xs text-muted">
            {method === "sold"
              ? `The sale price is booked to Finance as income (Asset sales).${bookValue !== null ? ` Book value today: ${kes(bookValue)}.` : ""}${expectedGainLoss !== null ? ` That is a ${expectedGainLoss >= 0 ? "gain" : "loss"} of ${kes(Math.abs(expectedGainLoss))}, kept on this asset.` : ""}`
              : "Nothing is booked to Finance. The asset is retired and its value is kept on this page."}
          </p>
          <Button type="submit" disabled={dispose.isPending} className="w-full">{dispose.isPending ? "Saving…" : "Dispose of asset"}</Button>
        </form>
      </Modal>
      <EditEntityModal entity="assets" id={id} record={asset} open={editOpen} onClose={() => setEditOpen(false)} invalidate={[["asset", id], ["assets"]]} />
      <ConfirmDeleteModal
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        title="Delete this asset?"
        message={`Delete ${asset.name} (${asset.asset_number})? ${asset.maintenance_records.length > 0 ? `Its ${asset.maintenance_records.length} maintenance record(s) are deleted with it. ` : ""}This can't be undone. An asset whose purchase is in Finance, or that has fuel logs or shop history, can't be deleted - use Dispose for those.`}
        path={`/api/v1/assets/${id}`}
        invalidate={[["assets"]]}
        onDeleted={() => router.push("/admin/assets")}
      />
      {editRecord && (
        <EditEntityModal entity="maintenance" id={`${id}:${editRecord.id}`} record={editRecord} open onClose={() => setEditRecord(null)} invalidate={[["asset", id], ["assets"]]} />
      )}
      <ConfirmDeleteModal
        open={deleteRecord !== null}
        onClose={() => setDeleteRecord(null)}
        title="Delete this maintenance record?"
        message={deleteRecord ? `Delete the ${deleteRecord.maintenance_type} record "${deleteRecord.description}" from ${formatDate(deleteRecord.maintenance_date)}? This can't be undone.` : ""}
        path={deleteRecord ? `/api/v1/assets/${id}/maintenance/${deleteRecord.id}` : ""}
        invalidate={[["asset", id], ["assets"]]}
      />
      <div className="mb-6 flex items-start justify-between">
        <div>
          <div className="mb-2 flex items-center gap-3"><StatusBadge status={asset.status} />{can("assets.manage") && <button type="button" onClick={() => setEditOpen(true)} className="rounded border border-hairline px-2 py-0.5 text-xs text-forest hover:bg-forest/5">Edit</button>}{can("assets.manage") && <button type="button" onClick={() => setDeleteOpen(true)} className="rounded border border-hairline px-2 py-0.5 text-xs text-clay hover:bg-clay/10">Delete</button>}</div>
          <h1 className="font-display text-2xl text-forest">{asset.name}</h1>
          <p className="text-sm text-muted">{asset.asset_number} · {assetCategoryLabel(asset.category ?? assetCategoryOfType(asset.asset_type))} · {assetTypeLabel(asset.asset_type)}</p>
        </div>
        <div className="text-right">
          <p className="text-xs uppercase tracking-wider text-muted">Current value</p>
          <p className="font-display text-2xl text-forest">
            {asset.current_value ? `KES ${Number(asset.current_value).toLocaleString()}` : "Unknown"}
          </p>
          <p className="text-xs text-muted">Maintenance to date: KES {Number(asset.total_maintenance_cost).toLocaleString()}</p>
        </div>
      </div>

      {can("assets.manage") && asset.status !== "disposed" && (
        <div className="mb-4 flex flex-wrap items-center gap-2">
          {asset.status === "reserved" ? (
            <p className="text-sm text-muted">Held by a shop order. It is sold when the order is paid, and released if the order is cancelled.</p>
          ) : (
            <>
              {asset.status === "for_sale" ? (
                <Button variant="ghost" disabled={setStatus.isPending} onClick={() => setStatus.mutate("in_use")}>Take off sale</Button>
              ) : (
                <Button variant="ghost" disabled={setStatus.isPending} onClick={() => setStatus.mutate("for_sale")}>Put up for sale</Button>
              )}
              <Button variant="ghost" onClick={() => { setDisposeError(null); setDisposeOpen(true); }}>Dispose…</Button>
              {asset.status === "for_sale" && <Link href="/admin/listings" className="text-sm text-forest underline">Add it to the shop from Listings</Link>}
            </>
          )}
          {actionError && <span className="text-sm text-clay">{actionError}</span>}
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {asset.status === "disposed" && (
          <Card className="md:col-span-2">
            <h2 className="mb-3 font-display text-lg text-forest">Disposal</h2>
            <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm md:grid-cols-4">
              <div><dt className="text-muted">How</dt><dd className="text-ink">{asset.disposal_method ? DISPOSAL_LABEL[asset.disposal_method] ?? asset.disposal_method : "Not recorded"}</dd></div>
              <div><dt className="text-muted">Date</dt><dd className="text-ink">{formatDate(asset.disposed_on, "-")}</dd></div>
              <div><dt className="text-muted">Sale price</dt><dd className="text-ink">{asset.disposal_proceeds ? kes(asset.disposal_proceeds) : "-"}</dd></div>
              <div><dt className="text-muted">Book value then</dt><dd className="text-ink">{asset.disposal_book_value ? kes(asset.disposal_book_value) : "-"}</dd></div>
              {asset.disposal_gain_loss != null && (
                <div><dt className="text-muted">{Number(asset.disposal_gain_loss) >= 0 ? "Gain" : "Loss"}</dt>
                  <dd className={Number(asset.disposal_gain_loss) >= 0 ? "text-forest" : "text-clay"}>{kes(Math.abs(Number(asset.disposal_gain_loss)))}</dd></div>
              )}
              {asset.disposal_notes && <div className="col-span-2"><dt className="text-muted">Notes</dt><dd className="text-ink">{asset.disposal_notes}</dd></div>}
            </dl>
          </Card>
        )}
        <Card>
          <h2 className="mb-2 font-display text-lg text-forest">Purchase in Finance</h2>
          {asset.purchase_recorded_at ? (
            <p className="text-sm text-ink">Recorded as an Equipment expense of {kes(asset.purchase_recorded_amount ?? 0)} on {formatDate(asset.purchase_recorded_at)}.</p>
          ) : !asset.acquisition_cost || Number(asset.acquisition_cost) <= 0 ? (
            <p className="text-sm text-muted">No acquisition cost is recorded, so there is no purchase to book to Finance.</p>
          ) : (
            <>
              <p className="mb-3 text-sm text-muted">The purchase of {kes(asset.acquisition_cost)} has not been booked to Finance. Book it only if it is not already there, for example through a purchase order. It can only be done once.</p>
              {can("assets.manage") && <Button variant="ghost" disabled={recordPurchase.isPending} onClick={() => { if (window.confirm(`Record the ${kes(asset.acquisition_cost ?? 0)} purchase in Finance as an Equipment expense?`)) recordPurchase.mutate(); }}>{recordPurchase.isPending ? "Recording…" : "Record purchase in Finance"}</Button>}
            </>
          )}
        </Card>
        <Card>
          <h2 className="mb-3 font-display text-lg text-forest">Details</h2>
          <dl className="space-y-2 text-sm">
            <div className="flex justify-between"><dt className="text-muted">Condition</dt><dd className="capitalize text-ink">{asset.condition}</dd></div>
            <div className="flex justify-between"><dt className="text-muted">Acquisition date</dt><dd className="text-ink">{formatDate(asset.acquisition_date, "-")}</dd></div>
            <div className="flex justify-between"><dt className="text-muted">Acquisition cost</dt><dd className="text-ink">{asset.acquisition_cost ? `KES ${Number(asset.acquisition_cost).toLocaleString()}` : "-"}</dd></div>
            <div className="flex justify-between"><dt className="text-muted">Useful life</dt><dd className="text-ink">{asset.useful_life_years ? `${asset.useful_life_years} years` : "-"}</dd></div>
            <div className="flex justify-between"><dt className="text-muted">Serial number</dt><dd className="text-ink">{asset.serial_number ?? "-"}</dd></div>
          </dl>
        </Card>

        <Card>
          <h2 className="mb-3 font-display text-lg text-forest">Maintenance log</h2>
          {error && <div className="mb-2"><ErrorState message={error} /></div>}
          <form
            onSubmit={(e) => { e.preventDefault(); addRecord.mutate(); }}
            className="mb-4 space-y-2"
          >
            <div className="grid grid-cols-2 gap-2">
              <Select value={maintenanceType} onChange={(e) => setMaintenanceType(e.target.value)}>
                {MAINTENANCE_TYPES.map((t) => (
                  <option key={t} value={t}>{t}</option>
                ))}
              </Select>
              <Input type="date" required value={maintenanceDate} onChange={(e) => setMaintenanceDate(e.target.value)} />
            </div>
            <Input placeholder="Description" required value={description} onChange={(e) => setDescription(e.target.value)} />
            <Input placeholder="Cost" type="number" min="0" step="0.01" value={cost} onChange={(e) => setCost(e.target.value)} />
            <Button type="submit" disabled={addRecord.isPending} className="w-full text-xs">
              {addRecord.isPending ? "Adding…" : "+ Add maintenance record"}
            </Button>
          </form>

          {asset.maintenance_records.length === 0 ? (
            <p className="text-sm text-muted">No maintenance recorded yet.</p>
          ) : (
            <ul className="space-y-2 text-sm">
              {asset.maintenance_records.map((r) => (
                <li key={r.id} className="border-b border-hairline/60 pb-2">
                  <div className="flex justify-between">
                    <span className="capitalize text-ink">{r.maintenance_type} - {r.description}</span>
                    <span className="text-muted">{r.cost ? `KES ${Number(r.cost).toLocaleString()}` : "-"}</span>
                  </div>
                  <div className="flex items-center justify-between">
                    <p className="text-xs text-muted">{formatDate(r.maintenance_date)}{r.performed_by ? ` · ${r.performed_by}` : ""}</p>
                    {can("assets.manage") && (
                      <span className="flex gap-1">
                        <button type="button" aria-label="Edit maintenance record" title="Edit" onClick={() => setEditRecord(r)} className="rounded p-1 text-muted transition-colors hover:bg-forest/10 hover:text-forest"><PencilIcon /></button>
                        <button type="button" aria-label="Delete maintenance record" title="Delete" onClick={() => setDeleteRecord(r)} className="rounded p-1 text-muted transition-colors hover:bg-clay/10 hover:text-clay"><TrashIcon /></button>
                      </span>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </AdminShell>
  );
}
