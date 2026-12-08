"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { AdminShell } from "@/components/admin-shell";
import { Button, Card, EmptyState, ErrorState, Input, Modal, Select, StatusBadge } from "@/components/ui";
import { TrashIcon } from "@/components/row-icons";
import { apiFetch, ApiError } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { days, type EmployeeBalances, type Holiday, type LeaveRequest, type LeaveType } from "@/lib/hr-types";
import type { Employee } from "@/lib/types";

const TABS = [["requests", "Requests"], ["balances", "Balances"], ["types", "Leave types"], ["holidays", "Public holidays"]] as const;
const STATUS_FILTERS = ["all", "pending", "approved", "rejected", "cancelled"] as const;
const errText = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

export default function LeavePage() {
  const [tab, setTab] = useState<(typeof TABS)[number][0]>("requests");
  return (
    <AdminShell>
      <div className="mb-6">
        <h1 className="font-display text-2xl text-forest">Leave</h1>
        <p className="text-sm text-muted">Requests and approval, each person&apos;s balance, leave types and public holidays. Sundays and public holidays are not counted as leave days.</p>
      </div>
      <div className="mb-5 flex gap-2" role="tablist">
        {TABS.map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
            className={clsx("rounded-full border px-4 py-1.5 text-sm transition-colors", tab === key ? "border-forest bg-forest text-paper" : "border-hairline bg-white/60 text-ink hover:bg-hairline/40")}>{label}</button>
        ))}
      </div>
      {tab === "requests" && <RequestsTab />}
      {tab === "balances" && <BalancesTab />}
      {tab === "types" && <TypesTab />}
      {tab === "holidays" && <HolidaysTab />}
    </AdminShell>
  );
}

function RequestsTab() {
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState<(typeof STATUS_FILTERS)[number]>("pending");
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState({ employee_id: "", leave_type_id: "", start_date: "", end_date: "", days: "", reason: "", approve_now: false });

  const requests = useQuery<LeaveRequest[]>({ queryKey: ["leave-requests", filter], queryFn: () => apiFetch<LeaveRequest[]>(`/api/v1/leave/requests${filter === "all" ? "" : `?status=${filter}`}`) });
  const employees = useQuery<Employee[]>({ queryKey: ["employees"], queryFn: () => apiFetch<Employee[]>("/api/v1/employees"), enabled: open });
  const types = useQuery<LeaveType[]>({ queryKey: ["leave-types"], queryFn: () => apiFetch<LeaveType[]>("/api/v1/leave/types") });
  const refresh = () => { queryClient.invalidateQueries({ queryKey: ["leave-requests"] }); queryClient.invalidateQueries({ queryKey: ["leave-balances"] }); };

  const create = useMutation({
    mutationFn: () => apiFetch("/api/v1/leave/requests", { method: "POST", body: JSON.stringify({ ...draft, days: draft.days || null, reason: draft.reason || null }) }),
    onSuccess: () => { setOpen(false); setError(null); setDraft({ ...draft, start_date: "", end_date: "", days: "", reason: "", approve_now: false }); refresh(); },
    onError: (e) => setError(errText(e, "Could not record the leave")),
  });
  const act = useMutation({
    mutationFn: ({ id, action, note }: { id: string; action: "approve" | "reject" | "cancel"; note?: string }) =>
      apiFetch(`/api/v1/leave/requests/${id}/${action}`, { method: "POST", body: JSON.stringify({ note: note || null }) }),
    onSuccess: refresh,
    onError: (e) => setError(errText(e, "Could not update the request")),
  });
  const decide = (r: LeaveRequest, action: "approve" | "reject" | "cancel") => {
    const note = action === "approve" ? "" : window.prompt(action === "reject" ? "Reason for rejecting (optional):" : "Reason for cancelling (optional):") ?? null;
    if (note === null) return;
    setError(null);
    act.mutate({ id: r.id, action, note });
  };

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        {STATUS_FILTERS.map((s) => (
          <button key={s} type="button" onClick={() => setFilter(s)}
            className={clsx("rounded-full border px-3 py-1 text-xs capitalize", filter === s ? "border-forest bg-forest text-paper" : "border-hairline bg-white/60 text-ink hover:bg-hairline/40")}>{s}</button>
        ))}
        <Button className="ml-auto" onClick={() => { setError(null); setOpen(true); }}>+ Record leave</Button>
      </div>
      {error && !open && <div className="mb-3"><ErrorState message={error} /></div>}
      {requests.isLoading && <p className="text-sm text-muted">Loading…</p>}
      {requests.data?.length === 0 && <EmptyState title="No leave requests" body={filter === "pending" ? "Nothing is waiting for a decision." : "Nothing matches this filter."} />}
      {requests.data && requests.data.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-hairline">
          <table className="w-full text-left text-sm">
            <thead className="bg-paper text-xs uppercase tracking-wider text-muted">
              <tr><th className="px-4 py-3">Employee</th><th className="px-4 py-3">Leave</th><th className="px-4 py-3">From</th><th className="px-4 py-3">To</th><th className="px-4 py-3">Days</th><th className="px-4 py-3">Status</th><th className="px-4 py-3" /></tr>
            </thead>
            <tbody>
              {requests.data.map((r, i) => (
                <tr key={r.id} className={i % 2 === 0 ? "bg-white/40" : "bg-white/70"}>
                  <td className="px-4 py-3"><span className="font-medium text-ink">{r.employee_name}</span><span className="block text-xs text-muted">{r.employee_number}</span></td>
                  <td className="px-4 py-3">{r.leave_type_name}{!r.is_paid && <span className="ml-1 text-xs text-muted">(unpaid)</span>}{r.reason && <span className="block text-xs text-muted">{r.reason}</span>}</td>
                  <td className="px-4 py-3 text-muted">{formatDate(r.start_date)}</td>
                  <td className="px-4 py-3 text-muted">{formatDate(r.end_date)}</td>
                  <td className="px-4 py-3">{days(r.days)}</td>
                  <td className="px-4 py-3"><StatusBadge status={r.status} />{r.review_note && <span className="block text-xs text-muted">{r.review_note}</span>}</td>
                  <td className="px-4 py-3 text-right whitespace-nowrap">
                    {r.status === "pending" && (
                      <>
                        <button type="button" disabled={act.isPending} className="mr-3 text-xs text-forest hover:underline" onClick={() => decide(r, "approve")}>Approve</button>
                        <button type="button" disabled={act.isPending} className="mr-3 text-xs text-clay hover:underline" onClick={() => decide(r, "reject")}>Reject</button>
                      </>
                    )}
                    {(r.status === "pending" || r.status === "approved") && <button type="button" disabled={act.isPending} className="text-xs text-muted hover:underline" onClick={() => decide(r, "cancel")}>Cancel</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Modal open={open} onClose={() => setOpen(false)} title="Record leave">
        <form onSubmit={(e) => { e.preventDefault(); setError(null); create.mutate(); }} className="space-y-3">
          {error && <ErrorState message={error} />}
          <Select id="lv-emp" label="Employee" required value={draft.employee_id} onChange={(e) => setDraft({ ...draft, employee_id: e.target.value })}>
            <option value="">Select…</option>
            {(employees.data ?? []).filter((x) => x.employment_status !== "terminated").map((x) => <option key={x.id} value={x.id}>{x.full_name} ({x.employee_number})</option>)}
          </Select>
          <Select id="lv-type" label="Type of leave" required value={draft.leave_type_id} onChange={(e) => setDraft({ ...draft, leave_type_id: e.target.value })}>
            <option value="">Select…</option>
            {(types.data ?? []).map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </Select>
          <div className="grid grid-cols-2 gap-3">
            <Input id="lv-start" label="First day" type="date" required value={draft.start_date} onChange={(e) => setDraft({ ...draft, start_date: e.target.value, end_date: draft.end_date || e.target.value })} />
            <Input id="lv-end" label="Last day" type="date" required value={draft.end_date} min={draft.start_date} onChange={(e) => setDraft({ ...draft, end_date: e.target.value })} />
          </div>
          <Input id="lv-days" label="Days (leave empty to count the working days; 0.5 for a half day)" type="number" step="0.5" min="0.5" value={draft.days} onChange={(e) => setDraft({ ...draft, days: e.target.value })} />
          <Input id="lv-reason" label="Reason (optional)" maxLength={255} value={draft.reason} onChange={(e) => setDraft({ ...draft, reason: e.target.value })} />
          <label className="flex items-center gap-2 text-sm text-ink"><input type="checkbox" checked={draft.approve_now} onChange={(e) => setDraft({ ...draft, approve_now: e.target.checked })} />Already agreed - record it as approved</label>
          <Button type="submit" disabled={create.isPending} className="w-full">{create.isPending ? "Saving…" : "Record leave"}</Button>
        </form>
      </Modal>
    </>
  );
}

function BalancesTab() {
  const queryClient = useQueryClient();
  const thisYear = new Date().getFullYear();
  const [year, setYear] = useState(thisYear);
  const [adjust, setAdjust] = useState<{ employee_id: string; employee_name: string; leave_type_id: string } | null>(null);
  const [form, setForm] = useState({ days: "", reason: "" });
  const [error, setError] = useState<string | null>(null);
  const { data, isLoading } = useQuery<EmployeeBalances[]>({ queryKey: ["leave-balances", year], queryFn: () => apiFetch<EmployeeBalances[]>(`/api/v1/leave/balances?year=${year}`) });
  const save = useMutation({
    mutationFn: () => apiFetch("/api/v1/leave/adjustments", { method: "POST", body: JSON.stringify({ employee_id: adjust!.employee_id, leave_type_id: adjust!.leave_type_id, year, days: form.days, reason: form.reason }) }),
    onSuccess: () => { setAdjust(null); setForm({ days: "", reason: "" }); setError(null); queryClient.invalidateQueries({ queryKey: ["leave-balances"] }); },
    onError: (e) => setError(errText(e, "Could not save the adjustment")),
  });
  const typeNames = Array.from(new Set((data ?? []).flatMap((e) => e.lines.map((l) => l.leave_type_name))));

  return (
    <>
      <div className="mb-4 flex items-center gap-2">
        <Select id="bal-year" label="Year" value={String(year)} onChange={(e) => setYear(Number(e.target.value))}>
          {[thisYear + 1, thisYear, thisYear - 1, thisYear - 2].map((y) => <option key={y} value={y}>{y}</option>)}
        </Select>
        <p className="mt-6 text-xs text-muted">Days left of the yearly allowance, after leave taken. A person hired part-way through the year gets a pro-rated allowance.</p>
      </div>
      {isLoading && <p className="text-sm text-muted">Loading…</p>}
      {data?.length === 0 && <EmptyState title="No employees yet" body="Add employees first." />}
      {data && data.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-hairline">
          <table className="w-full text-left text-sm">
            <thead className="bg-paper text-xs uppercase tracking-wider text-muted">
              <tr><th className="px-4 py-3">Employee</th>{typeNames.map((n) => <th key={n} className="px-4 py-3">{n}</th>)}</tr>
            </thead>
            <tbody>
              {data.map((e, i) => (
                <tr key={e.employee_id} className={i % 2 === 0 ? "bg-white/40" : "bg-white/70"}>
                  <td className="px-4 py-3"><span className="font-medium text-ink">{e.employee_name}</span><span className="block text-xs text-muted">{e.employee_number}</span></td>
                  {typeNames.map((n) => {
                    const l = e.lines.find((x) => x.leave_type_name === n);
                    if (!l) return <td key={n} className="px-4 py-3 text-muted">-</td>;
                    return (
                      <td key={n} className="px-4 py-3">
                        <span className={clsx("font-medium", Number(l.remaining) <= 0 ? "text-clay" : "text-ink")}>{days(l.remaining)}</span>
                        <span className="text-xs text-muted"> of {days(Number(l.entitlement) + Number(l.adjustments))}</span>
                        {Number(l.pending) > 0 && <span className="block text-xs text-brass">{days(l.pending)} waiting</span>}
                        <button type="button" className="block text-xs text-forest hover:underline" onClick={() => { setError(null); setAdjust({ employee_id: e.employee_id, employee_name: e.employee_name, leave_type_id: l.leave_type_id }); }}>Adjust</button>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Modal open={!!adjust} onClose={() => setAdjust(null)} title={`Adjust ${adjust?.employee_name ?? ""}'s leave (${year})`}>
        <form onSubmit={(e) => { e.preventDefault(); setError(null); save.mutate(); }} className="space-y-3">
          {error && <ErrorState message={error} />}
          <Input id="adj-days" label="Days to add (use a minus sign to take days off)" type="number" step="0.5" required value={form.days} onChange={(e) => setForm({ ...form, days: e.target.value })} placeholder="e.g. 5 for carried over, -2 for a correction" />
          <Input id="adj-reason" label="Reason" required maxLength={255} value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} placeholder="Carried over from last year" />
          <Button type="submit" disabled={save.isPending} className="w-full">{save.isPending ? "Saving…" : "Save adjustment"}</Button>
        </form>
      </Modal>
    </>
  );
}

function TypesTab() {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState({ name: "", days_per_year: "", is_paid: true, applies_to: "all" });
  const { data } = useQuery<LeaveType[]>({ queryKey: ["leave-types", "all"], queryFn: () => apiFetch<LeaveType[]>("/api/v1/leave/types?include_inactive=true") });
  const refresh = () => { queryClient.invalidateQueries({ queryKey: ["leave-types"] }); queryClient.invalidateQueries({ queryKey: ["leave-balances"] }); };
  const add = useMutation({
    mutationFn: () => apiFetch("/api/v1/leave/types", { method: "POST", body: JSON.stringify({ ...draft, days_per_year: draft.days_per_year || null }) }),
    onSuccess: () => { setOpen(false); setError(null); setDraft({ name: "", days_per_year: "", is_paid: true, applies_to: "all" }); refresh(); },
    onError: (e) => setError(errText(e, "Could not add the leave type")),
  });
  const update = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Record<string, unknown> }) => apiFetch(`/api/v1/leave/types/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
    onSuccess: refresh,
    onError: (e) => setError(errText(e, "Could not update the leave type")),
  });
  const edit = (t: LeaveType) => {
    const value = window.prompt(`Days per year for "${t.name}" (leave empty for no fixed allowance):`, t.days_per_year ?? "");
    if (value === null) return;
    update.mutate({ id: t.id, body: { days_per_year: value.trim() === "" ? null : value.trim() } });
  };
  return (
    <Card>
      <div className="mb-3 flex items-center justify-between">
        <p className="text-xs text-muted">The starting types follow the Kenyan Employment Act&apos;s minimums. Change them to match your own policy.</p>
        <Button variant="ghost" className="px-3 py-1 text-xs" onClick={() => { setError(null); setOpen(true); }}>+ Add type</Button>
      </div>
      {error && !open && <div className="mb-2"><ErrorState message={error} /></div>}
      <ul className="divide-y divide-hairline/60">
        {(data ?? []).map((t) => (
          <li key={t.id} className={clsx("flex items-center justify-between gap-3 py-2 text-sm", !t.is_active && "opacity-50")}>
            <div>
              <p className="font-medium text-ink">{t.name}{!t.is_active && <span className="ml-2 text-xs font-normal text-muted">(not in use)</span>}</p>
              <p className="text-xs text-muted">{t.days_per_year === null ? "No fixed allowance" : `${days(t.days_per_year)} days a year`} · {t.is_paid ? "Paid" : "Unpaid"}{t.applies_to !== "all" ? ` · ${t.applies_to} staff only` : ""}</p>
            </div>
            <div className="flex gap-3 text-xs">
              <button type="button" className="text-forest hover:underline" onClick={() => edit(t)}>Change days</button>
              <button type="button" className="text-forest hover:underline" onClick={() => update.mutate({ id: t.id, body: { is_active: !t.is_active } })}>{t.is_active ? "Stop using" : "Use again"}</button>
            </div>
          </li>
        ))}
      </ul>
      <Modal open={open} onClose={() => setOpen(false)} title="Add a leave type">
        <form onSubmit={(e) => { e.preventDefault(); setError(null); add.mutate(); }} className="space-y-3">
          {error && <ErrorState message={error} />}
          <Input id="lt-name" label="Name" required value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} placeholder="Study leave" />
          <Input id="lt-days" label="Days per year (empty for no fixed allowance)" type="number" step="0.5" min="0" value={draft.days_per_year} onChange={(e) => setDraft({ ...draft, days_per_year: e.target.value })} />
          <Select id="lt-applies" label="Offered to" value={draft.applies_to} onChange={(e) => setDraft({ ...draft, applies_to: e.target.value })}>
            <option value="all">Everyone</option><option value="female">Female staff only</option><option value="male">Male staff only</option>
          </Select>
          <label className="flex items-center gap-2 text-sm text-ink"><input type="checkbox" checked={draft.is_paid} onChange={(e) => setDraft({ ...draft, is_paid: e.target.checked })} />Paid leave</label>
          <Button type="submit" disabled={add.isPending} className="w-full">{add.isPending ? "Saving…" : "Add leave type"}</Button>
        </form>
      </Modal>
    </Card>
  );
}

function HolidaysTab() {
  const queryClient = useQueryClient();
  const thisYear = new Date().getFullYear();
  const [year, setYear] = useState(thisYear);
  const [draft, setDraft] = useState({ holiday_date: "", name: "" });
  const [error, setError] = useState<string | null>(null);
  const { data } = useQuery<Holiday[]>({ queryKey: ["leave-holidays", year], queryFn: () => apiFetch<Holiday[]>(`/api/v1/leave/holidays?year=${year}`) });
  const refresh = () => { queryClient.invalidateQueries({ queryKey: ["leave-holidays"] }); queryClient.invalidateQueries({ queryKey: ["leave-balances"] }); };
  const fixed = useMutation({ mutationFn: () => apiFetch(`/api/v1/leave/holidays/kenya-fixed?year=${year}`, { method: "POST" }), onSuccess: () => { setError(null); refresh(); }, onError: (e) => setError(errText(e, "Could not add the holidays")) });
  const add = useMutation({
    mutationFn: () => apiFetch("/api/v1/leave/holidays", { method: "POST", body: JSON.stringify(draft) }),
    onSuccess: () => { setDraft({ holiday_date: "", name: "" }); setError(null); refresh(); },
    onError: (e) => setError(errText(e, "Could not add the holiday")),
  });
  const remove = useMutation({ mutationFn: (id: string) => apiFetch(`/api/v1/leave/holidays/${id}`, { method: "DELETE" }), onSuccess: refresh });
  return (
    <Card>
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <Select id="hol-year" label="Year" value={String(year)} onChange={(e) => setYear(Number(e.target.value))}>
          {[thisYear + 1, thisYear, thisYear - 1].map((y) => <option key={y} value={y}>{y}</option>)}
        </Select>
        <Button variant="ghost" disabled={fixed.isPending} onClick={() => fixed.mutate()}>Add the fixed-date Kenyan holidays for {year}</Button>
      </div>
      <p className="mb-3 text-xs text-muted">That adds New Year, Labour Day, Madaraka Day, Mashujaa Day, Jamhuri Day, Christmas and Boxing Day. Easter and the Islamic holidays move each year, so add them by hand below.</p>
      {error && <div className="mb-3"><ErrorState message={error} /></div>}
      <form onSubmit={(e) => { e.preventDefault(); setError(null); add.mutate(); }} className="mb-4 flex flex-wrap items-end gap-3">
        <Input id="hol-date" label="Date" type="date" required value={draft.holiday_date} onChange={(e) => setDraft({ ...draft, holiday_date: e.target.value })} />
        <Input id="hol-name" label="Name" required value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} placeholder="Good Friday" />
        <Button type="submit" disabled={add.isPending}>Add holiday</Button>
      </form>
      {data?.length === 0 ? <p className="text-sm text-muted">No holidays listed for {year}.</p> : (
        <ul className="divide-y divide-hairline/60">
          {(data ?? []).map((h) => (
            <li key={h.id} className="flex items-center justify-between py-2 text-sm">
              <span><span className="mr-3 font-mono text-xs text-muted">{formatDate(h.holiday_date)}</span>{h.name}</span>
              <button type="button" title="Remove" aria-label={`Remove ${h.name}`} onClick={() => remove.mutate(h.id)} className="rounded p-1 text-muted transition-colors hover:bg-clay/10 hover:text-clay"><TrashIcon /></button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
