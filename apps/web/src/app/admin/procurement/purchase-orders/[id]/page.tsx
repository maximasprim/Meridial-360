"use client";

import { useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { AdminShell } from "@/components/admin-shell";
import { ConfirmDeleteModal } from "@/components/confirm-delete-modal";
import { EditEntityModal } from "@/components/edit-entity-modal";
import { PoForm, type PoSubmitBody } from "@/components/po-form";
import { PoReverseButton } from "@/components/po-reverse";
import { Card, StatusBadge, ErrorState, Button, Input, Modal, Select } from "@/components/ui";
import { apiFetch, ApiError } from "@/lib/api";
import type { ProductionCycle } from "@/lib/cycle-types";
import { useCan } from "@/lib/use-auth";
import type { InventoryItem, PurchaseOrderDetail, Supplier } from "@/lib/types";
import { formatDate, formatDateTime } from "@/lib/format";

const PO_TRANSITIONS: Record<string, string[]> = {
  requested: ["approved", "rejected", "cancelled"],
  approved: ["ordered", "cancelled"],
  ordered: ["received", "cancelled"],
  received: ["invoiced"],
  invoiced: ["paid"],
  paid: [],
  rejected: [],
  cancelled: [],
};

const METHODS: [string, string][] = [["bank", "Bank transfer"], ["mobile_money", "Mobile money (M-Pesa)"], ["cash", "Cash"], ["cheque", "Cheque"]];
const methodLabel = (v: string | null | undefined) => METHODS.find(([k]) => k === v)?.[1] ?? v ?? "-";
const CATEGORY_LABEL: Record<string, string> = {
  maintenance: "Repairs & maintenance", transport: "Transport & delivery", veterinary: "Veterinary", labour: "Labour", equipment: "Equipment or machinery",
  fuel: "Fuel", utilities: "Utilities", feed: "Animal feed", seed: "Seed", fertilizer: "Fertilizer", chemicals: "Chemicals", insurance: "Insurance",
  lease: "Lease or rent", marketing: "Marketing", other_expense: "Other expense",
};

export default function PurchaseOrderDetailPage() {
  const { id } = useParams<{ id: string }>();
  const queryClient = useQueryClient();
  const [statusError, setStatusError] = useState<string | null>(null);
  const [payOpen, setPayOpen] = useState(false);
  const [editOpen, setEditOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);
  const router = useRouter();
  const can = useCan();
  const [pay, setPay] = useState({ paid_on: new Date().toLocaleDateString("en-CA"), payment_method: "bank", payment_reference: "" });

  const poQuery = useQuery<PurchaseOrderDetail>({
    queryKey: ["purchase-order", id],
    queryFn: () => apiFetch<PurchaseOrderDetail>(`/api/v1/procurement/purchase-orders/${id}`),
  });
  const suppliersQuery = useQuery<Supplier[]>({
    queryKey: ["suppliers"],
    queryFn: () => apiFetch<Supplier[]>("/api/v1/procurement/suppliers"),
  });

  // Only needed while the edit form is open.
  const itemsQuery = useQuery<InventoryItem[]>({
    queryKey: ["inventory-items"],
    queryFn: () => apiFetch<InventoryItem[]>("/api/v1/inventory/items"),
    enabled: editOpen,
  });
  const cyclesQuery = useQuery<ProductionCycle[]>({
    queryKey: ["production-cycles"],
    queryFn: () => apiFetch<ProductionCycle[]>("/api/v1/production-cycles"),
    enabled: editOpen,
  });

  const saveOrder = useMutation({
    mutationFn: (body: PoSubmitBody) => apiFetch(`/api/v1/procurement/purchase-orders/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["purchase-order", id] });
      queryClient.invalidateQueries({ queryKey: ["purchase-orders"] });
      setEditError(null);
      setEditOpen(false);
    },
    onError: (err) => setEditError(err instanceof ApiError ? err.message : "Couldn't save the order."),
  });

  const changeStatus = useMutation({
    mutationFn: (body: { status: string; paid_on?: string; payment_method?: string; payment_reference?: string }) =>
      apiFetch(`/api/v1/procurement/purchase-orders/${id}/status`, {
        method: "PATCH", body: JSON.stringify(body),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["purchase-order", id] });
      queryClient.invalidateQueries({ queryKey: ["purchase-orders"] });
      queryClient.invalidateQueries({ queryKey: ["inventory-items"] });
      queryClient.invalidateQueries({ queryKey: ["finance"] });
      setStatusError(null);
      setPayOpen(false);
    },
    onError: (err) => setStatusError(err instanceof ApiError ? err.message : "Failed to change status"),
  });

  const recordInFinance = useMutation({
    mutationFn: () => apiFetch(`/api/v1/procurement/purchase-orders/${id}/record-in-finance`, { method: "POST" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["purchase-order", id] });
      queryClient.invalidateQueries({ queryKey: ["finance"] });
      setStatusError(null);
    },
    onError: (err) => setStatusError(err instanceof ApiError ? err.message : "Could not record it in Finance"),
  });

  if (poQuery.error) {
    return (
      <AdminShell>
        <ErrorState message={poQuery.error instanceof ApiError ? poQuery.error.message : "Failed to load purchase order"} />
      </AdminShell>
    );
  }
  if (!poQuery.data) {
    return (
      <AdminShell>
        <p className="text-sm text-muted">Loading…</p>
      </AdminShell>
    );
  }

  const po = poQuery.data;
  const supplier = suppliersQuery.data?.find((s) => s.id === po.supplier_id);
  const nextStatuses = PO_TRANSITIONS[po.status] ?? [];
  // Before goods are received nothing has reached the stock ledger or Finance, so the whole order can change; after, only its header.
  const fullEdit = ["requested", "approved", "ordered"].includes(po.status);
  const deletable = ["requested", "rejected", "cancelled"].includes(po.status);   // an approved/ordered order is cancelled first

  return (
    <AdminShell>
      {fullEdit ? (
        <Modal open={editOpen} onClose={() => setEditOpen(false)} title="Edit purchase order" size="lg">
          <PoForm
            error={editError}
            pending={saveOrder.isPending}
            suppliers={suppliersQuery.data ?? []}
            suppliersLoading={suppliersQuery.isLoading}
            items={itemsQuery.data ?? []}
            itemsLoading={itemsQuery.isLoading}
            cycles={(cyclesQuery.data ?? []).map((c) => ({ id: c.id, name: c.name }))}
            initial={{
              po_number: po.po_number,
              supplier_id: po.supplier_id,
              order_date: po.order_date ?? "",
              expected_delivery_date: po.expected_delivery_date ?? "",
              notes: po.notes ?? "",
              production_cycle_id: po.production_cycle_id ?? "",
              lines: po.items.map((i) => ({
                inventory_item_id: i.inventory_item_id ?? "",
                description: i.description,
                quantity: i.quantity,
                unit_cost: i.unit_cost,
                expense_category: i.expense_category && i.expense_category !== "other_expense" ? i.expense_category : "",
              })),
            }}
            onSubmit={(b) => { setEditError(null); saveOrder.mutate(b); }}
          />
        </Modal>
      ) : (
        <EditEntityModal entity="purchaseOrders" id={id} record={po} open={editOpen} onClose={() => setEditOpen(false)} invalidate={[["purchase-order", id], ["purchase-orders"]]} />
      )}
      <ConfirmDeleteModal
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        title="Delete this purchase order?"
        message={`Delete ${po.po_number}? It disappears from your lists, and a full copy is kept in the audit log. This can't be undone.`}
        path={`/api/v1/procurement/purchase-orders/${id}`}
        askReason
        invalidate={[["purchase-orders"]]}
        onDeleted={() => router.push("/admin/procurement")}
      />
      <div className="mb-6 flex items-start justify-between">
        <div>
          <div className="mb-2 flex items-center gap-3">
            <StatusBadge status={po.status} />
            {can("procurement.manage") && <button type="button" onClick={() => { setEditError(null); setEditOpen(true); }} className="rounded border border-hairline px-2 py-0.5 text-xs text-forest hover:bg-forest/5">Edit</button>}
            {can("procurement.manage") && deletable && <button type="button" onClick={() => setDeleteOpen(true)} className="rounded border border-hairline px-2 py-0.5 text-xs text-clay hover:bg-clay/10">Delete</button>}
            {["received", "invoiced", "paid"].includes(po.status) && <PoReverseButton id={id} poNumber={po.po_number} />}
          </div>
          <h1 className="font-display text-2xl text-forest">{po.po_number}</h1>
          <p className="text-sm text-muted">{supplier?.name ?? "Unknown supplier"}</p>
        </div>
        <div className="text-right">
          <p className="text-xs uppercase tracking-wider text-muted">Total</p>
          <p className="font-display text-2xl text-forest">KES {Number(po.total_amount).toLocaleString()}</p>
        </div>
      </div>

      {nextStatuses.length > 0 && (
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <span className="text-xs uppercase tracking-wider text-muted">Advance:</span>
          {nextStatuses.map((next) => (
            <Button
              key={next}
              variant="ghost"
              className="px-3 py-1 text-xs capitalize"
              disabled={changeStatus.isPending}
              onClick={() => (next === "paid" ? setPayOpen(true) : changeStatus.mutate({ status: next }))}
            >
              → {next.replace(/_/g, " ")}
            </Button>
          ))}
        </div>
      )}
      {statusError && <div className="mb-4"><ErrorState message={statusError} /></div>}
      {po.status === "ordered" && (
        <p className="mb-4 text-xs text-muted">
          Marking this "received" will post a real stock movement for every line linked to a tracked inventory item.
        </p>
      )}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <Card>
          <h2 className="mb-3 font-display text-lg text-forest">Line items</h2>
          <div className="space-y-2 text-sm">
            {po.items.map((item) => (
              <div key={item.id} className="flex justify-between border-b border-hairline/60 pb-2">
                <span className="text-ink">{item.description}{!item.inventory_item_id && <span className="block text-xs text-muted">{CATEGORY_LABEL[item.expense_category ?? "other_expense"] ?? item.expense_category}</span>}</span>
                <span className="font-medium text-ink">
                  {item.quantity} × KES {Number(item.unit_cost).toLocaleString()}
                </span>
              </div>
            ))}
          </div>
          {po.notes && <p className="mt-3 border-t border-hairline pt-3 text-sm text-muted">{po.notes}</p>}
        </Card>

        {po.status === "paid" && (
          <Card>
            <h2 className="mb-3 font-display text-lg text-forest">Payment</h2>
            <dl className="space-y-1 text-sm">
              <div className="flex justify-between"><dt className="text-muted">Paid on</dt><dd className="text-ink">{po.paid_on ? formatDate(po.paid_on) : "-"}</dd></div>
              <div className="flex justify-between"><dt className="text-muted">Method</dt><dd className="text-ink">{methodLabel(po.payment_method)}</dd></div>
              {po.payment_reference && <div className="flex justify-between"><dt className="text-muted">Reference</dt><dd className="text-ink">{po.payment_reference}</dd></div>}
              <div className="flex justify-between border-t border-hairline pt-2"><dt className="text-muted">In Finance</dt>
                <dd className="text-ink">{po.finance_recorded ? `KES ${Number(po.finance_amount ?? 0).toLocaleString()} booked` : Number(po.finance_amount ?? 0) > 0 ? "Not booked yet" : "Nothing to book (all stock)"}</dd></div>
            </dl>
            {!po.finance_recorded && Number(po.finance_amount ?? 0) > 0 && (
              <div className="mt-3">
                <p className="mb-2 text-xs text-muted">This order was paid before payments were booked to Finance. Book its non-stock lines (KES {Number(po.finance_amount).toLocaleString()}) now. It can only be done once.</p>
                <Button variant="ghost" className="px-3 py-1 text-xs" disabled={recordInFinance.isPending} onClick={() => recordInFinance.mutate()}>{recordInFinance.isPending ? "Recording…" : "Record in Finance"}</Button>
              </div>
            )}
            {Number(po.finance_amount ?? 0) < Number(po.total_amount) && <p className="mt-3 text-xs text-muted">Stock items on this order reach Finance when the stock is used, so their cost is not booked here.</p>}
          </Card>
        )}

        <Card>
          <h2 className="mb-3 font-display text-lg text-forest">Status history</h2>
          {po.status_history.length === 0 ? (
            <p className="text-sm text-muted">No status changes yet.</p>
          ) : (
            <ol className="relative space-y-4 border-l border-hairline pl-6">
              {po.status_history.map((event, i) => (
                <li key={i} className="relative">
                  <span className="absolute -left-[27px] top-1 h-2.5 w-2.5 rounded-full bg-brass" />
                  <p className="text-sm font-medium capitalize text-ink">
                    {event.from_status ? `${event.from_status.replace(/_/g, " ")} → ` : ""}
                    {event.to_status.replace(/_/g, " ")}
                  </p>
                  <p className="text-xs text-muted">{formatDateTime(event.changed_at)}</p>
                  {event.reason && <p className="text-xs text-muted">{event.reason}</p>}
                </li>
              ))}
            </ol>
          )}
        </Card>
      </div>

      <Modal open={payOpen} onClose={() => setPayOpen(false)} title={`Mark ${po.po_number} as paid`}>
        <form onSubmit={(e) => { e.preventDefault(); changeStatus.mutate({ status: "paid", paid_on: pay.paid_on, payment_method: pay.payment_method, payment_reference: pay.payment_reference.trim() || undefined }); }} className="space-y-3">
          {statusError && <ErrorState message={statusError} />}
          <Input id="pay-date" label="Date paid" type="date" required max={new Date().toLocaleDateString("en-CA")} value={pay.paid_on} onChange={(e) => setPay({ ...pay, paid_on: e.target.value })} />
          <Select id="pay-method" label="How was it paid?" value={pay.payment_method} onChange={(e) => setPay({ ...pay, payment_method: e.target.value })}>
            {METHODS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </Select>
          <Input id="pay-ref" label="Reference (cheque no., bank or M-Pesa code)" maxLength={64} value={pay.payment_reference} onChange={(e) => setPay({ ...pay, payment_reference: e.target.value })} />
          <p className="rounded-md bg-hairline/30 px-3 py-2 text-xs text-muted">
            {Number(po.finance_amount ?? 0) > 0
              ? `KES ${Number(po.finance_amount).toLocaleString()} for the lines that are not stock items will be recorded in Finance as an expense, dated ${formatDate(pay.paid_on)}.`
              : "Every line is a stock item, so nothing is recorded in Finance now."}
            {" "}Stock items are recorded when they are used, so their cost is not counted twice.
          </p>
          <Button type="submit" disabled={changeStatus.isPending} className="w-full">{changeStatus.isPending ? "Saving…" : "Mark as paid"}</Button>
        </form>
      </Modal>
    </AdminShell>
  );
}
