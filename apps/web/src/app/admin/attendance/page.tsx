"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { AdminShell } from "@/components/admin-shell";
import { Button, Card, EmptyState, ErrorState, Input, Select } from "@/components/ui";
import { apiFetch, ApiError } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { days, type AttendanceSummaryRow, type Roster, type RosterRow } from "@/lib/hr-types";

const STATUSES = [["present", "Present"], ["late", "Late"], ["half_day", "Half day"], ["absent", "Absent"], ["off", "Day off"]] as const;
const todayIso = () => new Date().toLocaleDateString("en-CA");   // yyyy-mm-dd on this computer
const hhmm = (t: string | null) => (t ? t.slice(0, 5) : "");
const errText = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

export default function AttendancePage() {
  const [tab, setTab] = useState<"day" | "month">("day");
  return (
    <AdminShell>
      <div className="mb-6">
        <h1 className="font-display text-2xl text-forest">Attendance</h1>
        <p className="text-sm text-muted">Who came to work each day, and when. Daily-rate staff are paid from these records. People on approved leave show as on leave.</p>
      </div>
      <div className="mb-5 flex gap-2" role="tablist">
        {([["day", "Daily register"], ["month", "Monthly summary"]] as const).map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
            className={clsx("rounded-full border px-4 py-1.5 text-sm transition-colors", tab === key ? "border-forest bg-forest text-paper" : "border-hairline bg-white/60 text-ink hover:bg-hairline/40")}>{label}</button>
        ))}
      </div>
      {tab === "day" ? <DayTab /> : <MonthTab />}
    </AdminShell>
  );
}

function DayTab() {
  const queryClient = useQueryClient();
  const [date, setDate] = useState(todayIso());
  const [error, setError] = useState<string | null>(null);
  const key = ["attendance-roster", date];
  const { data, isLoading } = useQuery<Roster>({ queryKey: key, queryFn: () => apiFetch<Roster>(`/api/v1/attendance/roster?date=${date}`) });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["attendance-roster"] });

  const everyone = useMutation({
    mutationFn: (rows: RosterRow[]) => apiFetch("/api/v1/attendance/bulk", { method: "POST", body: JSON.stringify({ work_date: date, rows: rows.map((r) => ({ employee_id: r.employee_id, status: "present" })) }) }),
    onSuccess: () => { setError(null); refresh(); },
    onError: (e) => setError(errText(e, "Could not record attendance")),
  });
  const unrecorded = (data?.rows ?? []).filter((r) => !r.record && !r.on_leave);
  const isFuture = date > todayIso();

  return (
    <>
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <Input id="att-date" label="Date" type="date" value={date} max={todayIso()} onChange={(e) => e.target.value && setDate(e.target.value)} />
        {unrecorded.length > 0 && !isFuture && (
          <Button variant="ghost" disabled={everyone.isPending} onClick={() => everyone.mutate(unrecorded)}>Mark the {unrecorded.length} not yet recorded as present</Button>
        )}
        <p className="pb-2 text-sm text-muted">{formatDate(date)}</p>
      </div>
      {data?.is_rest_day && <p className="mb-3 rounded-md border border-brass/40 bg-brass/10 px-3 py-2 text-sm text-ink">{data.holiday_name ? `Public holiday: ${data.holiday_name}.` : "Sunday."} Normally a rest day.</p>}
      {error && <div className="mb-3"><ErrorState message={error} /></div>}
      {isLoading && <p className="text-sm text-muted">Loading…</p>}
      {data?.rows.length === 0 && <EmptyState title="Nobody was employed on this day" body="Add employees, or choose another date." />}
      {data && data.rows.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-hairline">
          <table className="w-full text-left text-sm">
            <thead className="bg-paper text-xs uppercase tracking-wider text-muted">
              <tr><th className="px-4 py-3">Employee</th><th className="px-4 py-3">Expected</th><th className="px-4 py-3">Status</th><th className="px-4 py-3">Arrived</th><th className="px-4 py-3">Left</th><th className="px-4 py-3">Notes</th><th className="px-4 py-3" /></tr>
            </thead>
            <tbody>{data.rows.map((r, i) => <Row key={`${r.employee_id}-${date}-${r.record?.id ?? "new"}-${r.record?.status ?? ""}`} row={r} date={date} stripe={i % 2 === 0} isToday={date === todayIso()} onSaved={refresh} />)}</tbody>
          </table>
        </div>
      )}
    </>
  );
}

function Row({ row, date, stripe, isToday, onSaved }: { row: RosterRow; date: string; stripe: boolean; isToday: boolean; onSaved: () => void }) {
  const rec = row.record;
  const [status, setStatus] = useState(rec?.status ?? "present");
  const [clockIn, setClockIn] = useState(hhmm(rec?.clock_in ?? null));
  const [clockOut, setClockOut] = useState(hhmm(rec?.clock_out ?? null));
  const [notes, setNotes] = useState(rec?.notes ?? "");
  const [error, setError] = useState<string | null>(null);
  const dirty = !rec || status !== rec.status || clockIn !== hhmm(rec.clock_in) || clockOut !== hhmm(rec.clock_out) || notes !== (rec.notes ?? "");
  const noTimes = status === "absent" || status === "off";

  const save = useMutation({
    mutationFn: () => apiFetch(`/api/v1/attendance/${row.employee_id}/${date}`, { method: "PUT", body: JSON.stringify({
      status, clock_in: noTimes || !clockIn ? null : clockIn, clock_out: noTimes || !clockOut ? null : clockOut, notes: notes || null }) }),
    onSuccess: () => { setError(null); onSaved(); },
    onError: (e) => setError(errText(e, "Could not save")),
  });
  const clock = useMutation({
    mutationFn: (dir: "in" | "out") => apiFetch(`/api/v1/attendance/${row.employee_id}/clock-${dir}`, { method: "POST" }),
    onSuccess: () => { setError(null); onSaved(); },
    onError: (e) => setError(errText(e, "Could not clock")),
  });

  return (
    <tr className={stripe ? "bg-white/40" : "bg-white/70"}>
      <td className="px-4 py-2"><span className="font-medium text-ink">{row.employee_name}</span><span className="block text-xs text-muted">{row.job_title ?? row.employee_number}</span></td>
      <td className="px-4 py-2 text-xs text-muted">{row.shift_start ? `${hhmm(row.shift_start)}${row.shift_end ? ` - ${hhmm(row.shift_end)}` : ""}` : "-"}</td>
      {row.on_leave ? (
        <td colSpan={4} className="px-4 py-2 text-sm text-brass">On leave: {row.on_leave}</td>
      ) : (
        <>
          <td className="px-4 py-2">
            <select aria-label={`Status for ${row.employee_name}`} value={status} onChange={(e) => setStatus(e.target.value)} className="rounded-md border border-hairline bg-white px-2 py-1 text-sm">
              {STATUSES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </td>
          <td className="px-4 py-2"><input type="time" aria-label="Arrived" disabled={noTimes} value={clockIn} onChange={(e) => setClockIn(e.target.value)} className="rounded-md border border-hairline bg-white px-2 py-1 text-sm disabled:opacity-40" /></td>
          <td className="px-4 py-2"><input type="time" aria-label="Left" disabled={noTimes} value={clockOut} onChange={(e) => setClockOut(e.target.value)} className="rounded-md border border-hairline bg-white px-2 py-1 text-sm disabled:opacity-40" /></td>
          <td className="px-4 py-2"><input aria-label="Notes" maxLength={255} value={notes} onChange={(e) => setNotes(e.target.value)} className="w-40 rounded-md border border-hairline bg-white px-2 py-1 text-sm" /></td>
        </>
      )}
      <td className="px-4 py-2 text-right whitespace-nowrap">
        {!row.on_leave && (
          <>
            {isToday && !rec?.clock_in && <button type="button" disabled={clock.isPending} className="mr-3 text-xs text-forest hover:underline" onClick={() => clock.mutate("in")}>Clock in</button>}
            {isToday && rec?.clock_in && !rec.clock_out && <button type="button" disabled={clock.isPending} className="mr-3 text-xs text-forest hover:underline" onClick={() => clock.mutate("out")}>Clock out</button>}
            <Button variant="ghost" className="px-3 py-1 text-xs" disabled={!dirty || save.isPending} onClick={() => save.mutate()}>{save.isPending ? "Saving…" : rec ? "Save" : "Record"}</Button>
          </>
        )}
        {error && <span role="alert" className="mt-1 block max-w-[14rem] whitespace-normal text-xs text-clay">{error}</span>}
      </td>
    </tr>
  );
}

function MonthTab() {
  const [month, setMonth] = useState(todayIso().slice(0, 7));
  const [y, m] = month.split("-").map(Number);
  const start = `${month}-01`;
  const end = `${month}-${String(new Date(y, m, 0).getDate()).padStart(2, "0")}`;
  const { data, isLoading, error } = useQuery<AttendanceSummaryRow[]>({ queryKey: ["attendance-summary", month], queryFn: () => apiFetch<AttendanceSummaryRow[]>(`/api/v1/attendance/summary?start=${start}&end=${end}`) });
  return (
    <Card>
      <div className="mb-4 flex items-end gap-3">
        <Input id="att-month" label="Month" type="month" value={month} max={todayIso().slice(0, 7)} onChange={(e) => e.target.value && setMonth(e.target.value)} />
        <p className="pb-2 text-sm text-muted">{formatDate(start)} to {formatDate(end)}</p>
      </div>
      {error && <ErrorState message={errText(error, "Could not load the summary")} />}
      {isLoading && <p className="text-sm text-muted">Loading…</p>}
      {data && (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-xs uppercase tracking-wider text-muted">
              <tr><th className="py-2 pr-4">Employee</th><th className="py-2 pr-4">Present</th><th className="py-2 pr-4">Late</th><th className="py-2 pr-4">Half days</th><th className="py-2 pr-4">Absent</th><th className="py-2 pr-4">On leave</th><th className="py-2">Hours</th></tr>
            </thead>
            <tbody>
              {data.map((r) => (
                <tr key={r.employee_id} className="border-t border-hairline/60">
                  <td className="py-2 pr-4"><span className="font-medium text-ink">{r.employee_name}</span><span className="block text-xs text-muted">{r.employee_number}</span></td>
                  <td className="py-2 pr-4">{days(r.present)}</td><td className="py-2 pr-4">{days(r.late)}</td><td className="py-2 pr-4">{days(r.half_day)}</td>
                  <td className={clsx("py-2 pr-4", Number(r.absent) > 0 && "text-clay")}>{days(r.absent)}</td><td className="py-2 pr-4">{days(r.leave_days)}</td><td className="py-2">{days(r.hours)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
