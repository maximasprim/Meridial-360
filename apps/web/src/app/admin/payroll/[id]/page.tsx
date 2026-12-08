"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AdminShell } from "@/components/admin-shell";
import { Button, ErrorState, Input, Modal, Select, StatusBadge } from "@/components/ui";
import { TrashIcon } from "@/components/row-icons";
import { apiDownload, apiFetch, ApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { MONTHS, days, money, type Payslip, type PayrollRunDetail } from "@/lib/hr-types";

const errText = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);
const KINDS = [["earning", "Extra pay (taxed)"], ["reimbursement", "Reimbursement (not taxed)"], ["deduction", "Deduction"]] as const;

export default function PayrollRunPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [openSlip, setOpenSlip] = useState<string | null>(null);
  const key = ["payroll-run", id];

  const { data: run, error: loadError } = useQuery<PayrollRunDetail>({ queryKey: key, queryFn: () => apiFetch<PayrollRunDetail>(`/api/v1/payroll/runs/${id}`) });
  const refresh = () => { queryClient.invalidateQueries({ queryKey: key }); queryClient.invalidateQueries({ queryKey: ["payroll-runs"] }); queryClient.invalidateQueries({ queryKey: ["payslip"] }); };
  const act = useMutation({
    mutationFn: (action: "recalculate" | "approve" | "reopen" | "pay") => apiFetch(`/api/v1/payroll/runs/${id}/${action}`, { method: "POST" }),
    onSuccess: () => { setError(null); refresh(); },
    onError: (e) => setError(errText(e, "That did not work")),
  });
  const del = useMutation({
    mutationFn: () => apiFetch(`/api/v1/payroll/runs/${id}`, { method: "DELETE" }),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ["payroll-runs"] }); router.push("/admin/payroll"); },
    onError: (e) => setError(errText(e, "Could not delete the run")),
  });

  if (loadError) return <AdminShell><ErrorState message={errText(loadError, "Failed to load the payroll run")} /></AdminShell>;
  if (!run) return <AdminShell><p className="text-sm text-muted">Loading…</p></AdminShell>;

  const label = `${MONTHS[run.period_month - 1]} ${run.period_year}`;
  const draft = run.status === "draft";
  const confirmAct = (action: "recalculate" | "approve" | "reopen" | "pay", message: string) => { if (window.confirm(message)) act.mutate(action); };
  const warned = run.payslips.filter((p) => p.warnings).length;

  return (
    <AdminShell>
      <Link href="/admin/payroll" className="text-xs text-forest hover:underline">← All payroll runs</Link>
      <div className="mb-5 mt-2 flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="mb-1 flex items-center gap-3"><StatusBadge status={run.status} /></div>
          <h1 className="font-display text-2xl text-forest">Payroll for {label}</h1>
          <p className="text-sm text-muted">
            {run.employee_count} employee{run.employee_count === 1 ? "" : "s"}
            {run.approved_at && ` · approved ${formatDateTime(run.approved_at, { time: "short" })}`}{run.paid_at && ` · paid ${formatDateTime(run.paid_at, { time: "short" })}`}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="ghost" onClick={() => void apiDownload(`/api/v1/payroll/runs/${id}/export`, `payroll-${run.period_year}-${String(run.period_month).padStart(2, "0")}.csv`).catch((e) => setError(errText(e, "Could not download")))}>Export CSV</Button>
          {draft && <Button variant="ghost" disabled={act.isPending} onClick={() => confirmAct("recalculate", "Recalculate every payslip from the latest pay, attendance, leave and rates? One-off lines you added are kept.")}>Recalculate</Button>}
          {draft && <Button disabled={act.isPending} onClick={() => confirmAct("approve", `Approve the ${label} payroll? Approving locks the payslips.`)}>Approve</Button>}
          {run.status === "approved" && <Button variant="ghost" disabled={act.isPending} onClick={() => confirmAct("reopen", "Re-open this run so it can be changed?")}>Re-open</Button>}
          {run.status === "approved" && <Button disabled={act.isPending} onClick={() => confirmAct("pay", `Mark the ${label} payroll as paid? KES ${money(run.total_employer_cost)} will be recorded in Finance as a labour expense. This cannot be undone.`)}>Mark as paid</Button>}
          {draft && <Button variant="ghost" disabled={del.isPending} onClick={() => { if (window.confirm(`Delete the draft ${label} payroll?`)) del.mutate(); }}>Delete</Button>}
        </div>
      </div>
      {error && <div className="mb-4"><ErrorState message={error} /></div>}
      {warned > 0 && draft && <p className="mb-4 rounded-md border border-brass/40 bg-brass/10 px-3 py-2 text-sm text-ink">{warned} payslip{warned === 1 ? " has" : "s have"} a note to check (marked below) before you approve.</p>}

      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-4">
        {[["Gross pay", run.total_gross], ["Deducted: tax and statutory", run.total_statutory], ["Net pay to employees", run.total_net], ["Cost to employer", run.total_employer_cost]].map(([l, v]) => (
          <div key={l} className="rounded-lg border border-hairline bg-white/60 px-4 py-3"><p className="text-xs uppercase tracking-wider text-muted">{l}</p><p className="font-display text-xl text-forest">{money(v)}</p></div>
        ))}
      </div>

      <div className="overflow-x-auto rounded-lg border border-hairline">
        <table className="w-full text-left text-sm">
          <thead className="bg-paper text-xs uppercase tracking-wider text-muted">
            <tr><th className="px-4 py-3">Employee</th><th className="px-4 py-3 text-right">Gross</th><th className="px-4 py-3 text-right">PAYE</th><th className="px-4 py-3 text-right">NSSF</th><th className="px-4 py-3 text-right">SHIF</th><th className="px-4 py-3 text-right">Housing levy</th><th className="px-4 py-3 text-right">Other</th><th className="px-4 py-3 text-right">Net pay</th></tr>
          </thead>
          <tbody>
            {run.payslips.map((p, i) => (
              <tr key={p.id} className={`cursor-pointer ${i % 2 === 0 ? "bg-white/40" : "bg-white/70"} hover:bg-forest/5`} onClick={() => setOpenSlip(p.id)}>
                <td className="px-4 py-3">
                  <span className="font-medium text-forest">{p.employee_name}</span>
                  <span className="block text-xs text-muted">{p.employee_number} · {p.pay_frequency}{p.days_paid !== null ? ` · ${days(p.days_paid)} days` : ""}</span>
                  {p.warnings && <span className="block text-xs text-brass">⚠ {p.warnings}</span>}
                </td>
                <td className="px-4 py-3 text-right">{money(p.gross_pay)}</td><td className="px-4 py-3 text-right">{money(p.paye)}</td><td className="px-4 py-3 text-right">{money(p.nssf_employee)}</td>
                <td className="px-4 py-3 text-right">{money(p.shif)}</td><td className="px-4 py-3 text-right">{money(p.housing_levy_employee)}</td><td className="px-4 py-3 text-right">{money(p.other_deductions)}</td>
                <td className={`px-4 py-3 text-right font-medium ${Number(p.net_pay) < 0 ? "text-clay" : "text-ink"}`}>{money(p.net_pay)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-xs text-muted">Click a payslip to see how it is made up, add a one-off line, or download it as a PDF. Employer contributions (NSSF, housing levy, NITA) total KES {money(run.total_employer_contributions)} and are not taken from pay.</p>

      <PayslipModal payslipId={openSlip} draft={draft} onClose={() => setOpenSlip(null)} onChanged={refresh} />
    </AdminShell>
  );
}

function PayslipModal({ payslipId, draft, onClose, onChanged }: { payslipId: string | null; draft: boolean; onClose: () => void; onChanged: () => void }) {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [line, setLine] = useState({ kind: "earning", label: "", amount: "" });
  const key = ["payslip", payslipId];
  const { data: p } = useQuery<Payslip>({ queryKey: key, queryFn: () => apiFetch<Payslip>(`/api/v1/payroll/payslips/${payslipId}`), enabled: !!payslipId });
  const changed = (fresh: Payslip) => { queryClient.setQueryData(key, fresh); onChanged(); setError(null); };
  const add = useMutation({
    mutationFn: () => apiFetch<Payslip>(`/api/v1/payroll/payslips/${payslipId}/adjustments`, { method: "POST", body: JSON.stringify({ kind: line.kind, label: line.label.trim(), amount: line.amount }) }),
    onSuccess: (fresh) => { changed(fresh); setLine({ kind: "earning", label: "", amount: "" }); },
    onError: (e) => setError(errText(e, "Could not add the line")),
  });
  const drop = useMutation({
    mutationFn: (adjustmentId: string) => apiFetch<Payslip>(`/api/v1/payroll/payslips/${payslipId}/adjustments/${adjustmentId}`, { method: "DELETE" }),
    onSuccess: changed,
    onError: (e) => setError(errText(e, "Could not remove the line")),
  });
  const removeFromRun = useMutation({
    mutationFn: () => apiFetch(`/api/v1/payroll/payslips/${payslipId}`, { method: "DELETE" }),
    onSuccess: () => { onChanged(); onClose(); },
    onError: (e) => setError(errText(e, "Could not remove the payslip")),
  });

  const row = (label: string, value: string | number | null, strong = false) => (
    <div className={`flex justify-between py-1 text-sm ${strong ? "border-t border-hairline font-medium text-ink" : "text-muted"}`}><span>{label}</span><span className={strong ? "" : "text-ink"}>{value === null ? "-" : money(value)}</span></div>
  );

  return (
    <Modal open={!!payslipId} onClose={onClose} title={p ? `${p.employee_name} · ${MONTHS[(p.period_month ?? 1) - 1]} ${p.period_year}` : "Payslip"}>
      {!p ? <p className="text-sm text-muted">Loading…</p> : (
        <div className="space-y-4">
          {error && <ErrorState message={error} />}
          {p.warnings && <p className="rounded-md border border-brass/40 bg-brass/10 px-3 py-2 text-xs text-ink">{p.warnings}</p>}
          <div>
            {row(`Basic pay (${p.pay_frequency}${p.days_paid !== null ? `, ${days(p.days_paid)} days` : ""})`, p.basic_earned)}
            {p.adjustments.filter((a) => a.kind === "earning").map((a) => row(a.label, a.amount))}
            {row("Gross pay", p.gross_pay, true)}
            {row("NSSF", p.nssf_employee)}{row("SHIF", p.shif)}{row("Affordable housing levy", p.housing_levy_employee)}
            {row("Taxable pay", p.taxable_pay)}{row("PAYE", p.paye)}
            {p.adjustments.filter((a) => a.kind === "deduction").map((a) => row(a.label, a.amount))}
            {row("Total deductions", p.total_deductions, true)}
            {p.adjustments.filter((a) => a.kind === "reimbursement").map((a) => row(`${a.label} (not taxed)`, a.amount))}
            {row("Net pay", p.net_pay, true)}
          </div>
          <p className="text-xs text-muted">Paid by {p.payment_method ? p.payment_method.replace("_", " ") : "not set"}{p.payment_destination ? ` to ${p.payment_destination}` : ""}. Employer adds NSSF {money(p.nssf_employer)}, housing levy {money(p.housing_levy_employer)} and NITA {money(p.nita_levy)}.</p>

          {p.adjustments.length > 0 && (
            <div>
              <p className="mb-1 text-xs font-medium uppercase tracking-wider text-muted">Extra lines</p>
              <ul className="divide-y divide-hairline/60 text-sm">
                {p.adjustments.map((a) => (
                  <li key={a.id} className="flex items-center justify-between py-1.5">
                    <span>{a.label} <span className="text-xs text-muted">· {a.kind} · {a.source === "recurring" ? "recurring" : "this run only"}</span></span>
                    <span className="flex items-center gap-2">{money(a.amount)}
                      {draft && <button type="button" title="Remove" aria-label={`Remove ${a.label}`} onClick={() => drop.mutate(a.id)} className="rounded p-1 text-muted transition-colors hover:bg-clay/10 hover:text-clay"><TrashIcon /></button>}
                    </span>
                  </li>
                ))}
              </ul>
              {draft && <p className="mt-1 text-xs text-muted">A recurring line comes back when you recalculate. To stop it for good, pause it on the employee&apos;s page.</p>}
            </div>
          )}

          {draft && (
            <form onSubmit={(e) => { e.preventDefault(); setError(null); add.mutate(); }} className="space-y-2 border-t border-hairline pt-3">
              <p className="text-xs font-medium uppercase tracking-wider text-muted">Add a line to this payslip</p>
              <Select id="ps-kind" label="Type" value={line.kind} onChange={(e) => setLine({ ...line, kind: e.target.value })}>{KINDS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>
              <div className="grid grid-cols-2 gap-3">
                <Input id="ps-label" label="Name" required value={line.label} onChange={(e) => setLine({ ...line, label: e.target.value })} placeholder="Overtime, advance…" />
                <Input id="ps-amount" label="Amount (KES)" type="number" step="0.01" min="0.01" required value={line.amount} onChange={(e) => setLine({ ...line, amount: e.target.value })} />
              </div>
              <Button type="submit" variant="ghost" disabled={add.isPending}>{add.isPending ? "Adding…" : "Add line"}</Button>
            </form>
          )}

          <div className="flex flex-wrap gap-2 border-t border-hairline pt-3">
            <Button variant="ghost" onClick={() => void apiDownload(`/api/v1/payroll/payslips/${p.id}/pdf`, `payslip-${p.employee_number}-${p.period_year}-${String(p.period_month ?? 1).padStart(2, "0")}.pdf`).catch((e) => setError(errText(e, "Could not download")))}>Download payslip (PDF)</Button>
            {draft && <Button variant="ghost" disabled={removeFromRun.isPending} onClick={() => { if (window.confirm(`Take ${p.employee_name} out of this run?`)) removeFromRun.mutate(); }}>Remove from this run</Button>}
          </div>
        </div>
      )}
    </Modal>
  );
}
