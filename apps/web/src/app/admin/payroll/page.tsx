"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { AdminShell } from "@/components/admin-shell";
import { Button, Card, EmptyState, ErrorState, Input, Modal, Select, StatusBadge } from "@/components/ui";
import { apiFetch, ApiError } from "@/lib/api";
import { MONTHS, money, type PayrollRun, type PayrollRunDetail, type PayrollSettings } from "@/lib/hr-types";

const errText = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

export default function PayrollPage() {
  const [tab, setTab] = useState<"runs" | "settings">("runs");
  return (
    <AdminShell>
      <div className="mb-6">
        <h1 className="font-display text-2xl text-forest">Payroll</h1>
        <p className="text-sm text-muted">A payroll run turns each month&apos;s pay, attendance, leave and the statutory rates into payslips. Approve it, then mark it paid to record the cost in Finance.</p>
      </div>
      <div className="mb-5 flex gap-2" role="tablist">
        {([["runs", "Payroll runs"], ["settings", "Statutory rates"]] as const).map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
            className={clsx("rounded-full border px-4 py-1.5 text-sm transition-colors", tab === key ? "border-forest bg-forest text-paper" : "border-hairline bg-white/60 text-ink hover:bg-hairline/40")}>{label}</button>
        ))}
      </div>
      {tab === "runs" ? <RunsTab /> : <SettingsTab />}
    </AdminShell>
  );
}

function RunsTab() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const now = new Date();
  const prev = new Date(now.getFullYear(), now.getMonth() - 1, 1);
  const [open, setOpen] = useState(false);
  const [year, setYear] = useState(prev.getFullYear());
  const [month, setMonth] = useState(prev.getMonth() + 1);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<PayrollRunDetail | null>(null);
  const { data, isLoading } = useQuery<PayrollRun[]>({ queryKey: ["payroll-runs"], queryFn: () => apiFetch<PayrollRun[]>("/api/v1/payroll/runs") });

  const create = useMutation({
    mutationFn: () => apiFetch<PayrollRunDetail>("/api/v1/payroll/runs", { method: "POST", body: JSON.stringify({ year, month }) }),
    onSuccess: (run) => {
      queryClient.invalidateQueries({ queryKey: ["payroll-runs"] });
      if (run.skipped.length === 0) { setOpen(false); router.push(`/admin/payroll/${run.id}`); } else setCreated(run);   // show who was left out before moving on
    },
    onError: (e) => setError(errText(e, "Could not start the run")),
  });
  const years = [now.getFullYear(), now.getFullYear() - 1, now.getFullYear() - 2];

  return (
    <>
      <div className="mb-4 flex justify-end"><Button onClick={() => { setError(null); setCreated(null); setOpen(true); }}>+ New payroll run</Button></div>
      {isLoading && <p className="text-sm text-muted">Loading…</p>}
      {data?.length === 0 && <EmptyState title="No payroll runs yet" body="Make sure each employee has basic pay set (on their page under Pay & payment details), then start a run for a month." />}
      {data && data.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-hairline">
          <table className="w-full text-left text-sm">
            <thead className="bg-paper text-xs uppercase tracking-wider text-muted">
              <tr><th className="px-4 py-3">Month</th><th className="px-4 py-3">Status</th><th className="px-4 py-3">Employees</th><th className="px-4 py-3 text-right">Gross pay</th><th className="px-4 py-3 text-right">Net pay</th><th className="px-4 py-3 text-right">Cost to employer</th></tr>
            </thead>
            <tbody>
              {data.map((r, i) => (
                <tr key={r.id} className={i % 2 === 0 ? "bg-white/40" : "bg-white/70"}>
                  <td className="px-4 py-3"><Link href={`/admin/payroll/${r.id}`} className="font-medium text-forest hover:underline">{MONTHS[r.period_month - 1]} {r.period_year}</Link></td>
                  <td className="px-4 py-3"><StatusBadge status={r.status} /></td>
                  <td className="px-4 py-3">{r.employee_count}</td>
                  <td className="px-4 py-3 text-right">{money(r.total_gross)}</td><td className="px-4 py-3 text-right">{money(r.total_net)}</td><td className="px-4 py-3 text-right">{money(r.total_employer_cost)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Modal open={open} onClose={() => setOpen(false)} title={created ? "Payroll run created" : "New payroll run"}>
        {created ? (
          <div className="space-y-3 text-sm">
            <p>{created.employee_count} payslip{created.employee_count === 1 ? "" : "s"} created for {MONTHS[created.period_month - 1]} {created.period_year}.</p>
            <div className="rounded-md border border-brass/40 bg-brass/10 p-3">
              <p className="mb-1 font-medium text-ink">Left out of this run:</p>
              <ul className="list-disc pl-5 text-muted">{created.skipped.map((s) => <li key={s.employee_id}>{s.employee_name}: {s.reason}</li>)}</ul>
            </div>
            <Button className="w-full" onClick={() => router.push(`/admin/payroll/${created.id}`)}>Open the run</Button>
          </div>
        ) : (
          <form onSubmit={(e) => { e.preventDefault(); setError(null); create.mutate(); }} className="space-y-3">
            {error && <ErrorState message={error} />}
            <div className="grid grid-cols-2 gap-3">
              <Select id="run-month" label="Month" value={String(month)} onChange={(e) => setMonth(Number(e.target.value))}>{MONTHS.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}</Select>
              <Select id="run-year" label="Year" value={String(year)} onChange={(e) => setYear(Number(e.target.value))}>{years.map((y) => <option key={y} value={y}>{y}</option>)}</Select>
            </div>
            <p className="text-xs text-muted">Everyone with basic pay set gets a draft payslip. Daily-rate staff are paid from the days in Attendance, and unpaid leave is deducted from monthly pay. You can change anything before approving.</p>
            <Button type="submit" disabled={create.isPending} className="w-full">{create.isPending ? "Working…" : "Create the run"}</Button>
          </form>
        )}
      </Modal>
    </>
  );
}

type Draft = { bands: { up_to: string; rate: string }[]; personal_relief: string; nssf_rate: string; nssf_upper_limit: string; shif_rate: string; shif_minimum: string; housing_levy_rate: string; housing_levy_employer_rate: string; nita_levy: string; unpaid_leave_divisor: string };
const toDraft = (s: PayrollSettings): Draft => ({
  bands: s.paye_bands.map((b) => ({ up_to: b.up_to == null ? "" : String(Number(b.up_to)), rate: String(Number(b.rate)) })),
  personal_relief: String(Number(s.personal_relief)), nssf_rate: String(Number(s.nssf_rate)), nssf_upper_limit: String(Number(s.nssf_upper_limit)), shif_rate: String(Number(s.shif_rate)),
  shif_minimum: String(Number(s.shif_minimum)), housing_levy_rate: String(Number(s.housing_levy_rate)), housing_levy_employer_rate: String(Number(s.housing_levy_employer_rate)),
  nita_levy: String(Number(s.nita_levy)), unpaid_leave_divisor: String(s.unpaid_leave_divisor),
});

function SettingsTab() {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { data } = useQuery<PayrollSettings>({ queryKey: ["payroll-settings"], queryFn: async () => { const s = await apiFetch<PayrollSettings>("/api/v1/payroll/settings"); setDraft((d) => d ?? toDraft(s)); return s; } });
  const save = useMutation({
    mutationFn: () => {
      const d = draft!;
      return apiFetch<PayrollSettings>("/api/v1/payroll/settings", { method: "PUT", body: JSON.stringify({
        paye_bands: d.bands.map((b, i) => ({ up_to: i === d.bands.length - 1 || b.up_to === "" ? null : b.up_to, rate: b.rate })),
        personal_relief: d.personal_relief, nssf_rate: d.nssf_rate, nssf_upper_limit: d.nssf_upper_limit, shif_rate: d.shif_rate, shif_minimum: d.shif_minimum,
        housing_levy_rate: d.housing_levy_rate, housing_levy_employer_rate: d.housing_levy_employer_rate, nita_levy: d.nita_levy, unpaid_leave_divisor: Number(d.unpaid_leave_divisor) }) });
    },
    onSuccess: (s) => { setDraft(toDraft(s)); setSaved(true); setError(null); queryClient.setQueryData(["payroll-settings"], s); },
    onError: (e) => { setError(errText(e, "Could not save the rates")); setSaved(false); },
  });
  if (!draft || !data) return <p className="text-sm text-muted">Loading…</p>;
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => { setDraft({ ...draft, [k]: v }); setSaved(false); };
  const setBand = (i: number, patch: Partial<Draft["bands"][number]>) => set("bands", draft.bands.map((b, j) => (j === i ? { ...b, ...patch } : b)));
  const field = (id: string, label: string, key: Exclude<keyof Draft, "bands">, step = "0.01") => (
    <Input id={id} label={label} type="number" step={step} min="0" required value={draft[key]} onChange={(e) => set(key, e.target.value)} />
  );

  return (
    <Card>
      <div className="mb-4 rounded-md border border-brass/40 bg-brass/10 px-3 py-2 text-sm text-ink">
        {data.is_default ? "These are the standard Kenyan rates as at December 2026. " : ""}
        Tax law changes, and payroll is only as right as these figures: have your accountant confirm them before you pay anyone, and update them when the law changes. A proposal to raise the PAYE exempt threshold had been announced but was not yet law at the time of writing.
      </div>
      {error && <div className="mb-3"><ErrorState message={error} /></div>}
      <form onSubmit={(e) => { e.preventDefault(); setError(null); save.mutate(); }} className="space-y-6">
        <section>
          <h2 className="mb-2 font-display text-lg text-forest">PAYE (income tax), per month</h2>
          <div className="space-y-2">
            {draft.bands.map((b, i) => {
              const last = i === draft.bands.length - 1;
              return (
                <div key={i} className="flex flex-wrap items-end gap-3">
                  <Input id={`band-up-${i}`} label={last ? "Above the previous band" : "Monthly pay up to (KES)"} type="number" step="1" min="1" disabled={last} value={last ? "" : b.up_to} required={!last} onChange={(e) => setBand(i, { up_to: e.target.value })} />
                  <Input id={`band-rate-${i}`} label="Rate (%)" type="number" step="0.01" min="0" max="100" required value={b.rate} onChange={(e) => setBand(i, { rate: e.target.value })} />
                  {draft.bands.length > 1 && <button type="button" className="pb-2 text-xs text-clay hover:underline" onClick={() => set("bands", draft.bands.filter((_, j) => j !== i))}>Remove</button>}
                </div>
              );
            })}
            <button type="button" className="text-sm text-forest hover:underline" onClick={() => set("bands", [...draft.bands.slice(0, -1), { up_to: "", rate: "30" }, draft.bands[draft.bands.length - 1]])}>+ Add a band</button>
          </div>
          <div className="mt-3 max-w-xs">{field("relief", "Personal relief per month (KES)", "personal_relief")}</div>
        </section>
        <section>
          <h2 className="mb-2 font-display text-lg text-forest">Contributions</h2>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {field("nssf-rate", "NSSF rate (%) - employee and employer", "nssf_rate")}
            {field("nssf-cap", "NSSF upper earnings limit (KES)", "nssf_upper_limit")}
            {field("shif-rate", "SHIF rate (%) of gross pay", "shif_rate")}
            {field("shif-min", "SHIF minimum per month (KES)", "shif_minimum")}
            {field("house-ee", "Housing levy - employee (%)", "housing_levy_rate")}
            {field("house-er", "Housing levy - employer (%)", "housing_levy_employer_rate")}
            {field("nita", "NITA levy per employee per month (KES)", "nita_levy")}
            {field("divisor", "Days a month's pay is divided by for unpaid leave", "unpaid_leave_divisor", "1")}
          </div>
        </section>
        <div className="flex items-center gap-3">
          <Button type="submit" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save rates"}</Button>
          {saved && <span className="text-sm text-forest">Saved. New runs and recalculated drafts use these rates; approved and paid payslips do not change.</span>}
        </div>
      </form>
    </Card>
  );
}
