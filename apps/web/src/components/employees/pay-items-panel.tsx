"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, ErrorState, Input, Modal, Select } from "@/components/ui";
import { TrashIcon } from "@/components/row-icons";
import { apiFetch, ApiError } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { money, type PayItem } from "@/lib/hr-types";

const KINDS = [
  { value: "earning", label: "Allowance or extra pay (taxed)" },
  { value: "reimbursement", label: "Reimbursement (not taxed)" },
  { value: "deduction", label: "Deduction (loan, SACCO, advance)" },
];
const kindLabel = (v: string) => KINDS.find((k) => k.value === v)?.label.split(" (")[0] ?? v;

/** Allowances and deductions that go on this person's payslip every month until they end. Needs payroll.manage. */
export function PayItemsPanel({ employeeId }: { employeeId: string }) {
  const queryClient = useQueryClient();
  const key = ["pay-items", employeeId];
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState({ kind: "earning", label: "", amount: "", start_date: "", end_date: "" });

  const { data } = useQuery<PayItem[]>({ queryKey: key, queryFn: () => apiFetch<PayItem[]>(`/api/v1/payroll/pay-items?employee_id=${employeeId}`) });
  const refresh = () => queryClient.invalidateQueries({ queryKey: key });
  const add = useMutation({
    mutationFn: () => apiFetch("/api/v1/payroll/pay-items", { method: "POST", body: JSON.stringify({
      employee_id: employeeId, kind: draft.kind, label: draft.label.trim(), amount: draft.amount, start_date: draft.start_date || null, end_date: draft.end_date || null }) }),
    onSuccess: () => { setOpen(false); setError(null); setDraft({ kind: "earning", label: "", amount: "", start_date: "", end_date: "" }); refresh(); },
    onError: (e) => setError(e instanceof ApiError ? e.message : "Could not add the item"),
  });
  const toggle = useMutation({
    mutationFn: (item: PayItem) => apiFetch(`/api/v1/payroll/pay-items/${item.id}`, { method: "PATCH", body: JSON.stringify({ is_active: !item.is_active }) }),
    onSuccess: refresh,
  });
  const remove = useMutation({ mutationFn: (id: string) => apiFetch(`/api/v1/payroll/pay-items/${id}`, { method: "DELETE" }), onSuccess: refresh });

  return (
    <Card className="md:col-span-2">
      <div className="mb-3 flex items-start justify-between gap-3">
        <div>
          <h2 className="font-display text-lg text-forest">Recurring pay items</h2>
          <p className="text-xs text-muted">Added to every payslip while active: a housing allowance, a SACCO deduction, a loan repayment.</p>
        </div>
        <Button variant="ghost" className="px-3 py-1 text-xs" onClick={() => { setError(null); setOpen(true); }}>+ Add</Button>
      </div>
      {!data || data.length === 0 ? <p className="text-sm text-muted">None.</p> : (
        <ul className="divide-y divide-hairline/60">
          {data.map((i) => (
            <li key={i.id} className={`flex items-center justify-between gap-3 py-2 text-sm ${i.is_active ? "" : "opacity-50"}`}>
              <div>
                <p className="font-medium text-ink">{i.label} <span className="font-normal text-muted">· {kindLabel(i.kind)}</span></p>
                <p className="text-xs text-muted">{i.start_date || i.end_date ? `${i.start_date ? formatDate(i.start_date) : "always"} to ${i.end_date ? formatDate(i.end_date) : "no end"}` : "No end date"}</p>
              </div>
              <div className="flex items-center gap-3">
                <span className="font-medium text-ink">KES {money(i.amount)}</span>
                <button type="button" onClick={() => toggle.mutate(i)} className="text-xs text-forest hover:underline">{i.is_active ? "Pause" : "Resume"}</button>
                <button type="button" title="Remove" aria-label={`Remove ${i.label}`} onClick={() => { if (window.confirm(`Remove "${i.label}"?`)) remove.mutate(i.id); }}
                  className="rounded p-1 text-muted transition-colors hover:bg-clay/10 hover:text-clay"><TrashIcon /></button>
              </div>
            </li>
          ))}
        </ul>
      )}
      <Modal open={open} onClose={() => setOpen(false)} title="Add a recurring pay item">
        <form onSubmit={(e) => { e.preventDefault(); setError(null); add.mutate(); }} className="space-y-3">
          {error && <ErrorState message={error} />}
          <Select id="pi-kind" label="Type" value={draft.kind} onChange={(e) => setDraft({ ...draft, kind: e.target.value })}>
            {KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
          </Select>
          <Input id="pi-label" label="Name" required value={draft.label} onChange={(e) => setDraft({ ...draft, label: e.target.value })} placeholder="Housing allowance" />
          <Input id="pi-amount" label="Amount per month (KES)" type="number" min="0.01" step="0.01" required value={draft.amount} onChange={(e) => setDraft({ ...draft, amount: e.target.value })} />
          <div className="grid grid-cols-2 gap-3">
            <Input id="pi-start" label="From (optional)" type="date" value={draft.start_date} onChange={(e) => setDraft({ ...draft, start_date: e.target.value })} />
            <Input id="pi-end" label="Until (optional)" type="date" value={draft.end_date} onChange={(e) => setDraft({ ...draft, end_date: e.target.value })} />
          </div>
          <Button type="submit" disabled={add.isPending} className="w-full">{add.isPending ? "Saving…" : "Add item"}</Button>
        </form>
      </Modal>
    </Card>
  );
}
