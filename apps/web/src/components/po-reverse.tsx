"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, ErrorState, Input, Modal } from "@/components/ui";
import { apiFetch, ApiError } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { useMe } from "@/lib/use-auth";

interface Preview {
  can_reverse: boolean;
  blockers: string[];
  finance: { category: string; amount: string; date: string }[];
  stock: { item: string; quantity: string; unit: string }[];
  stock_payment: string;
  asset_links: number;
}

const kes = (v: string) => `KES ${Number(v).toLocaleString()}`;

/** "Reverse & delete" for a received, invoiced or paid purchase order. Shown to the Farm Owner only (the server checks too). */
export function PoReverseButton({ id, poNumber }: { id: string; poNumber: string }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const isOwner = useMe().data?.user.roles.some((r) => r.name === "Farm Owner") ?? false;
  const router = useRouter();
  const queryClient = useQueryClient();
  const path = `/api/v1/procurement/purchase-orders/${id}`;

  const preview = useQuery<Preview>({
    queryKey: ["purchase-order-reversal", id],
    queryFn: () => apiFetch<Preview>(`${path}/reversal-preview`),
    enabled: open && isOwner,
    gcTime: 0,
  });
  const reverse = useMutation({
    mutationFn: () => apiFetch(`${path}/reverse?reason=${encodeURIComponent(reason.trim())}`, { method: "POST" }),
    onSuccess: () => {
      ["purchase-orders", "inventory-items", "finance"].forEach((k) => queryClient.invalidateQueries({ queryKey: [k] }));
      router.push("/admin/procurement");
    },
  });

  if (!isOwner) return null;
  const p = preview.data;
  const error = preview.error ?? reverse.error;

  return (
    <>
      <button type="button" onClick={() => { setReason(""); reverse.reset(); setOpen(true); }} className="rounded border border-hairline px-2 py-0.5 text-xs text-clay hover:bg-clay/10">Reverse &amp; delete</button>
      <Modal open={open} onClose={() => setOpen(false)} title={`Reverse ${poNumber}?`}>
        <div className="space-y-3 text-sm text-ink">
          {error && <ErrorState message={error instanceof ApiError ? error.message : "Couldn't reverse this order. Please try again."} />}
          {!p && !preview.error && <p className="text-muted">Checking what this order changed…</p>}
          {p && !p.can_reverse && (
            <div>
              <p className="mb-1 font-medium">This order can&apos;t be reversed yet:</p>
              <ul className="list-disc pl-5">{p.blockers.map((b) => <li key={b}>{b}</li>)}</ul>
            </div>
          )}
          {p && p.can_reverse && (
            <>
              <ul className="list-disc space-y-1 pl-5">
                {p.finance.map((f) => <li key={f.category}>Finance: {kes(f.amount)} {f.category.replace(/_/g, " ")} of {formatDate(f.date)} is cancelled out</li>)}
                {p.stock.map((s, i) => <li key={i}>Stock: {Number(s.quantity).toLocaleString()} {s.unit} of {s.item} is taken back out</li>)}
                {Number(p.stock_payment) > 0 && <li>The {kes(p.stock_payment)} paid for stock items is removed from the cash and bank figures</li>}
                {p.asset_links > 0 && <li>The payment is unlinked from the asset it was counted towards (the asset stays)</li>}
                <li>The order is removed from your lists. A copy is kept in the audit log.</li>
              </ul>
              <p className="text-xs text-muted">This corrects your records only. It does not get money back from the supplier. It can&apos;t be undone.</p>
              <Input id="reverse-reason" label="Reason (required)" maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} />
            </>
          )}
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
            {p?.can_reverse && (
              <Button type="button" className="!bg-clay hover:!bg-clay/90" disabled={reverse.isPending || reason.trim().length < 3} onClick={() => reverse.mutate()}>
                {reverse.isPending ? "Reversing…" : "Reverse & delete"}
              </Button>
            )}
          </div>
        </div>
      </Modal>
    </>
  );
}
