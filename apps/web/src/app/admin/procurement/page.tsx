"use client";

import Link from "next/link";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { AdminShell } from "@/components/admin-shell";
import { ConfirmDeleteModal } from "@/components/confirm-delete-modal";
import { EditEntityModal } from "@/components/edit-entity-modal";
import { useCan } from "@/lib/use-auth";
import { Card, Button, Input, Modal, ErrorState, EmptyState, StatusBadge } from "@/components/ui";
import { BulkImportModal } from "@/components/bulk-import-modal";
import { PoForm, type PoSubmitBody } from "@/components/po-form";
import { apiFetch, ApiError } from "@/lib/api";
import type { Supplier, PurchaseOrder, InventoryItem } from "@/lib/types";
import { formatDate } from "@/lib/format";

export default function ProcurementPage() {
  const queryClient = useQueryClient();
  const [supplierModalOpen, setSupplierModalOpen] = useState(false);
  const [editingSupplier, setEditingSupplier] = useState<Supplier | null>(null);
  const [deletingSupplier, setDeletingSupplier] = useState<Supplier | null>(null);
  const can = useCan();
  const [poModalOpen, setPoModalOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [supplierError, setSupplierError] = useState<string | null>(null);
  const [poError, setPoError] = useState<string | null>(null);

  const suppliersQuery = useQuery<Supplier[]>({
    queryKey: ["suppliers"],
    queryFn: () => apiFetch<Supplier[]>("/api/v1/procurement/suppliers"),
  });
  const poQuery = useQuery<PurchaseOrder[]>({
    queryKey: ["purchase-orders"],
    queryFn: () => apiFetch<PurchaseOrder[]>("/api/v1/procurement/purchase-orders"),
  });
  const itemsQuery = useQuery<InventoryItem[]>({
    queryKey: ["inventory-items"],
    queryFn: () => apiFetch<InventoryItem[]>("/api/v1/inventory/items"),
    enabled: poModalOpen,
  });

  const createSupplier = useMutation({
    mutationFn: (body: { name: string; phone?: string; email?: string; contact_person?: string }) =>
      apiFetch("/api/v1/procurement/suppliers", { method: "POST", body: JSON.stringify(body) }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["suppliers"] });
      setSupplierModalOpen(false);
      setSupplierError(null);
    },
    onError: (err) => setSupplierError(err instanceof ApiError ? err.message : "Failed to create supplier"),
  });

  const createPo = useMutation({
    mutationFn: (body: PoSubmitBody) => apiFetch("/api/v1/procurement/purchase-orders", { method: "POST", body: JSON.stringify(body) }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["purchase-orders"] });
      setPoModalOpen(false);
      setPoError(null);
    },
    onError: (err) => setPoError(err instanceof ApiError ? err.message : "Failed to create purchase order"),
  });

  return (
    <AdminShell>
      <div className="mb-3 flex items-center justify-between">
        <div>
          <h1 className="font-display text-2xl text-forest">Procurement</h1>
          <p className="text-sm text-muted">Suppliers and purchase orders - receiving goods posts real stock movements.</p>
        </div>
        <Button variant="ghost" onClick={() => setImportOpen(true)}>Import suppliers CSV</Button>
      </div>

      <div className="mb-4">
        <div className="mb-2 flex items-center justify-between">
          <h2 className="font-display text-lg text-forest">Suppliers</h2>
          <Button onClick={() => { setSupplierError(null); setSupplierModalOpen(true); }}>+ New supplier</Button>
        </div>
        {suppliersQuery.error && (
          <ErrorState message={suppliersQuery.error instanceof ApiError ? suppliersQuery.error.message : "Failed to load suppliers"} />
        )}
        {suppliersQuery.data && suppliersQuery.data.length === 0 && (
          <EmptyState title="No suppliers yet" body="Add a supplier before creating a purchase order." />
        )}
        {suppliersQuery.data && suppliersQuery.data.length > 0 && (
          <div className="grid grid-cols-1 gap-2 md:grid-cols-2 lg:grid-cols-3">
            {suppliersQuery.data.map((s) => (
              <Card key={s.id}>
                <div className="flex items-start justify-between gap-2">
                  <h3 className="font-display text-lg text-forest">{s.name}</h3>
                  {can("procurement.manage") && (
                    <span className="flex gap-1">
                      <button type="button" onClick={() => setEditingSupplier(s)} className="rounded border border-hairline px-2 py-0.5 text-xs text-forest hover:bg-forest/5">Edit</button>
                      <button type="button" onClick={() => setDeletingSupplier(s)} className="rounded border border-hairline px-2 py-0.5 text-xs text-clay hover:bg-clay/10">Delete</button>
                    </span>
                  )}
                </div>
                <p className="text-sm text-muted">{s.contact_person ?? "-"}</p>
                <p className="text-xs text-muted">{s.phone ?? s.email ?? "No contact info"}</p>
              </Card>
            ))}
          </div>
        )}
      </div>

      <div>
        <div className="mb-2 flex items-center justify-between">
          <h2 className="font-display text-lg text-forest">Purchase orders</h2>
          <Button onClick={() => { setPoError(null); setPoModalOpen(true); }}>+ New purchase order</Button>
        </div>
        {poQuery.error && (
          <ErrorState message={poQuery.error instanceof ApiError ? poQuery.error.message : "Failed to load purchase orders"} />
        )}
        {poQuery.data && poQuery.data.length === 0 && (
          <EmptyState title="No purchase orders yet" body="Create one to start tracking goods on order." />
        )}
        {poQuery.data && poQuery.data.length > 0 && (
          <div className="overflow-hidden rounded-lg border border-hairline">
            <table className="w-full text-left text-sm">
              <thead className="bg-forest text-paper">
                <tr>
                  <th className="px-4 py-3 font-medium">PO Number</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                  <th className="px-4 py-3 font-medium">Total</th>
                  <th className="px-4 py-3 font-medium">Expected delivery</th>
                </tr>
              </thead>
              <tbody>
                {poQuery.data.map((po, i) => (
                  <tr key={po.id} className={i % 2 === 0 ? "bg-white/40" : "bg-white/70"}>
                    <td className="px-4 py-3">
                      <Link href={`/admin/procurement/purchase-orders/${po.id}`} className="font-mono text-xs text-forest hover:underline">
                        {po.po_number}
                      </Link>
                    </td>
                    <td className="px-4 py-3"><StatusBadge status={po.status} /></td>
                    <td className="px-4 py-3 text-ink">KES {Number(po.total_amount).toLocaleString()}</td>
                    <td className="px-4 py-3 text-muted">{formatDate(po.expected_delivery_date, "-")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <Modal open={supplierModalOpen} onClose={() => setSupplierModalOpen(false)} title="New supplier">
        <SupplierForm error={supplierError} pending={createSupplier.isPending} onSubmit={(b) => createSupplier.mutate(b)} />
      </Modal>

      <Modal open={poModalOpen} onClose={() => setPoModalOpen(false)} title="New purchase order" size="lg">
        <PoForm
          error={poError}
          pending={createPo.isPending}
          suppliers={suppliersQuery.data ?? []}
          suppliersLoading={suppliersQuery.isLoading}
          items={itemsQuery.data ?? []}
          itemsLoading={itemsQuery.isLoading}
          onSubmit={(b) => createPo.mutate(b)}
          onAddSupplier={() => { setPoModalOpen(false); setSupplierError(null); setSupplierModalOpen(true); }}
        />
      </Modal>

      {editingSupplier && (
        <EditEntityModal entity="suppliers" id={editingSupplier.id} record={editingSupplier} open onClose={() => setEditingSupplier(null)} invalidate={[["suppliers"]]} />
      )}
      <ConfirmDeleteModal
        open={deletingSupplier !== null}
        onClose={() => setDeletingSupplier(null)}
        title="Delete this supplier?"
        message={deletingSupplier ? `Delete ${deletingSupplier.name}? This can't be undone. A supplier that has purchase orders or assets can't be deleted - mark it inactive instead (Edit, then untick "Active supplier").` : ""}
        path={deletingSupplier ? `/api/v1/procurement/suppliers/${deletingSupplier.id}` : ""}
        invalidate={[["suppliers"]]}
      />
      <BulkImportModal
        open={importOpen}
        onClose={() => setImportOpen(false)}
        endpoint="/api/v1/bulk-import/suppliers"
        invalidateKeys={[["suppliers"]]}
      />
    </AdminShell>
  );
}

function SupplierForm({
  onSubmit,
  error,
  pending,
}: {
  onSubmit: (body: { name: string; phone?: string; email?: string; contact_person?: string }) => void;
  error: string | null;
  pending: boolean;
}) {
  const [name, setName] = useState("");
  const [contactPerson, setContactPerson] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit({
          name, contact_person: contactPerson || undefined,
          phone: phone || undefined, email: email || undefined,
        });
      }}
      className="space-y-3"
    >
      {error && <ErrorState message={error} />}
      <Input id="sup-name" label="Supplier name" required value={name} onChange={(e) => setName(e.target.value)} />
      <Input id="sup-contact" label="Contact person" value={contactPerson} onChange={(e) => setContactPerson(e.target.value)} />
      <Input id="sup-phone" label="Phone" value={phone} onChange={(e) => setPhone(e.target.value)} />
      <Input id="sup-email" label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
      <Button type="submit" disabled={pending} className="w-full">
        {pending ? "Creating…" : "Create supplier"}
      </Button>
    </form>
  );
}
