"use client";

import Link from "next/link";
import { Fragment, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, ErrorState, Input } from "@/components/ui";
import { apiFetch, ApiError } from "@/lib/api";
import { useCan } from "@/lib/use-auth";
import { AdgBarsChart, WeightProgressChart } from "@/components/weights/weight-charts";
import {
  adgText, BAND_CHIP, BAND_LABEL, fullDate, kg, SCHEDULE_CHIP, SCHEDULE_LABEL, shortDate, STAGE_CHIP, STAGE_LABEL, type AnimalWeights,
} from "@/lib/weights-types";

const daysBetween = (from?: string | null, to?: string | null) =>
  from && to ? Math.max(0, Math.round((Date.parse(to) - Date.parse(from)) / 86_400_000)) : null;

/** One animal's performance: stage, gain vs target, projection, charts, and a table of every weighing.
 * Used in the Weights page (in a dialog) and in the Weights tab of the animal's own page. */
export function AnimalPerformance({ animalId, showLink = false, showTable = true }: { animalId: string; showLink?: boolean; showTable?: boolean }) {
  const can = useCan();
  const qc = useQueryClient();
  const q = useQuery<AnimalWeights>({ queryKey: ["weights", "animal", animalId], queryFn: () => apiFetch<AnimalWeights>(`/api/v1/weights/animals/${animalId}`) });
  const [target, setTarget] = useState<string | null>(null);
  const [days, setDays] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: (v: { weight: number | null; days: number | null }) => apiFetch(`/api/v1/weights/animals/${animalId}/target`, { method: "PUT", body: JSON.stringify({ target_weight_kg: v.weight, target_days: v.days }) }),
    onSuccess: () => { setTarget(null); setDays(null); setErr(null); void qc.invalidateQueries({ queryKey: ["weights"] }); },
    onError: (e) => setErr(e instanceof ApiError ? e.message : "Could not save the target"),
  });

  // Editing or removing a weight in the table below (needs the same permission as setting targets)
  const [editId, setEditId] = useState<string | null>(null);
  const [editKg, setEditKg] = useState("");
  const [editDate, setEditDate] = useState("");
  const [delId, setDelId] = useState<string | null>(null);
  const [delReason, setDelReason] = useState("");
  const [rowErr, setRowErr] = useState<string | null>(null);
  const refreshWeights = () => {
    for (const key of ["weights", "livestock", "feedlot"]) void qc.invalidateQueries({ queryKey: [key] });
  };
  const correct = useMutation({
    mutationFn: (v: { id: string; weight: number; date: string }) =>
      apiFetch(`/api/v1/weights/animals/${animalId}/records/${v.id}`, { method: "PUT", body: JSON.stringify({ weight_kg: v.weight, recorded_on: v.date }) }),
    onSuccess: () => { setEditId(null); setRowErr(null); refreshWeights(); },
    onError: (e) => setRowErr(e instanceof ApiError ? e.message : "Could not save the change"),
  });
  const remove = useMutation({
    mutationFn: (v: { id: string; reason: string }) =>
      apiFetch(`/api/v1/weights/animals/${animalId}/records/${v.id}/void`, { method: "POST", body: JSON.stringify({ reason: v.reason.trim() || null }) }),
    onSuccess: () => { setDelId(null); setDelReason(""); setRowErr(null); refreshWeights(); },
    onError: (e) => setRowErr(e instanceof ApiError ? e.message : "Could not remove the weight"),
  });
  const busy = correct.isPending || remove.isPending;
  const today = new Date().toLocaleDateString("en-CA");   // yyyy-mm-dd, the farm computer's own date

  if (q.isLoading) return <p className="text-sm text-muted">Loading…</p>;
  if (q.error || !q.data) return <ErrorState message={q.error instanceof ApiError ? q.error.message : "Could not load this animal's weights"} />;
  const d = q.data, a = d.animal;
  const canChange = can("weights.targets");
  const atLastWeigh = daysBetween(a.start_date, a.last_weighed);   // days on the farm from entry to the last weigh day

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2">
        <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${STAGE_CHIP[a.stage]}`}>{STAGE_LABEL[a.stage]}</span>
        {a.schedule && <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${SCHEDULE_CHIP[a.schedule]}`}>{SCHEDULE_LABEL[a.schedule]}{a.schedule === "behind" && a.days_late ? ` by ~${a.days_late} days` : ""}</span>}
        {a.hold_reason && <span className="rounded-full bg-clay/15 px-2.5 py-0.5 text-xs text-clay">On hold: {a.hold_reason}</span>}
        {a.adg_band && <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${BAND_CHIP[a.adg_band]}`}>{BAND_LABEL[a.adg_band]} growth</span>}
        {a.flags.includes("stale_weight") && <span className="rounded-full bg-brass/25 px-2.5 py-0.5 text-xs text-ink">Not weighed for {a.days_since_weighed} days</span>}
        {showLink && <Link href={`/admin/livestock/${a.id}`} className="ml-auto text-sm text-forest hover:underline">Open animal →</Link>}
      </div>

      {a.adg_alert && (
        <div role="alert" className="rounded-md border border-clay/30 bg-clay/5 px-3 py-2 text-sm text-clay">
          Check these weights: the daily gain between {fullDate(a.adg_alert.from_date)} ({kg(a.adg_alert.from_kg)}) and {fullDate(a.adg_alert.to_date)} ({kg(a.adg_alert.to_kg)}) was{" "}
          <b>{a.adg_alert.adg > 0 ? "+" : ""}{a.adg_alert.adg.toFixed(2)} kg/day</b>, outside ±{a.adg_alert.threshold}. One of them may be a mistake.
        </div>
      )}

      <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
        <Fact label="Entry weight" value={kg(a.start_kg)} hint={a.start_date ? `on ${fullDate(a.start_date)}` : undefined} />
        <Fact label="Latest weight" value={kg(a.current_kg)} hint={a.last_weighed ? `on ${fullDate(a.last_weighed)}` : undefined} />
        <Fact label="Overall gain so far" value={kg(a.gain_kg)} hint={a.start_kg != null && a.current_kg != null ? "since entry" : undefined} />
        <Fact label="ADG (overall)" value={adgText(a.overall_adg ?? a.adg)} hint={a.recent_adg != null ? `Recent (last two weighings): ${a.recent_adg.toFixed(2)} kg/day` : undefined} />
        <Fact label="Days on farm" value={a.days_on_farm != null ? `${a.days_on_farm} ${a.days_on_farm === 1 ? "day" : "days"}` : "-"}
          hint={atLastWeigh != null ? `${atLastWeigh} ${atLastWeigh === 1 ? "day" : "days"} at last weighing` : undefined}
          extra={a.target_days ? (a.days_left != null ? (a.days_left > 0 ? `of ${a.target_days} target · ${a.days_left} left` : `of ${a.target_days} target · used up`) : `of ${a.target_days} target`) : undefined} />
        <Fact label="Still to gain" value={kg(a.remaining_kg)} hint={a.progress_pct != null ? `${a.progress_pct.toFixed(0)}% of the way` : undefined} />
        <Fact label="Expected readiness" value={a.stage === "ready" ? "Now" : a.est_ready_date ? shortDate(a.est_ready_date) : "-"}
          hint={a.days_to_ready != null && a.stage !== "ready" ? (a.days_to_ready === 0 ? "any day now" : `in about ${a.days_to_ready} days`) : undefined} />
        <Fact label="Target" value={kg(a.target_kg)} hint={a.target_source === "batch" ? "from its batch" : a.target_source === "animal" ? "set for this animal" : a.target_source === "default" ? "default target" : "none set"} />
        {a.target_days && a.required_adg != null ? <Fact label="Needs to gain" value={adgText(a.required_adg)} hint={a.plan_adg != null ? `plan ${a.plan_adg.toFixed(2)} kg/day` : undefined} /> : null}
      </dl>

      {a.progress_pct != null && (
        <div aria-label={`${a.progress_pct}% of target weight`}>
          <div className="h-2.5 overflow-hidden rounded-full bg-hairline"><div className="h-full rounded-full bg-forest" style={{ width: `${a.progress_pct}%` }} /></div>
        </div>
      )}

      <div>
        <h3 className="mb-1 font-display text-base text-forest">Weight over time</h3>
        <WeightProgressChart data={d} />
      </div>
      <div>
        <h3 className="mb-1 font-display text-base text-forest">Daily gain between weighings</h3>
        <AdgBarsChart data={d} />
      </div>

      {can("weights.targets") && (
        <div className="rounded-md border border-hairline bg-white/60 p-3">
          <p className="mb-2 text-sm font-medium text-ink">Targets for this animal</p>
          <div className="flex flex-wrap items-end gap-2">
            <div className="w-36">
              <Input id={`tw-${animalId}`} type="number" inputMode="decimal" min="1" step="0.5" placeholder="e.g. 450" value={target ?? (a.target_source === "animal" ? String(a.target_kg ?? "") : "")}
                onChange={(e) => setTarget(e.target.value)} aria-label="Target weight in kg" />
            </div>
            <div className="w-36">
              <Input id={`td-${animalId}`} type="number" inputMode="numeric" min="1" step="1" placeholder="days on farm" value={days ?? (a.target_days_source === "animal" ? String(a.target_days ?? "") : "")}
                onChange={(e) => setDays(e.target.value)} aria-label="Target days on the farm" />
            </div>
            <Button disabled={save.isPending || (target === null && days === null)}
              onClick={() => save.mutate({
                weight: target !== null ? (target === "" ? null : Number(target)) : (a.target_source === "animal" ? a.target_kg : null),
                days: days !== null ? (days === "" ? null : Number(days)) : (a.target_days_source === "animal" ? a.target_days : null) })}>Save</Button>
            {(a.target_source === "animal" || a.target_days_source === "animal") && <Button variant="ghost" disabled={save.isPending} onClick={() => save.mutate({ weight: null, days: null })}>Use batch targets</Button>}
          </div>
          <p className="mt-1 text-xs text-muted">These override the batch targets for this animal only. Leave a box empty to use the batch (or the default) for it.</p>
          {err && <p className="mt-1 text-xs text-clay">{err}</p>}
        </div>
      )}

      {showTable && d.series.length > 0 && (
        <div className="overflow-x-auto">
          {rowErr && <p role="alert" className="mb-2 text-xs text-clay">{rowErr}</p>}
          <table className="w-full text-left text-sm">
            <thead><tr className="border-b border-hairline text-xs uppercase tracking-wider text-muted">
              <th className="pb-2 pr-3 font-medium">Date</th><th className="pb-2 pr-3 font-medium">Weight</th>
              <th className="pb-2 pr-3 font-medium">Change</th><th className="pb-2 pr-3 font-medium">Daily gain</th>
              {canChange && <th className="pb-2 font-medium"><span className="sr-only">Actions</span></th>}</tr></thead>
            <tbody>
              {[...d.series].reverse().map((p) => {
                const id = p.record_id ?? null;
                const editing = id !== null && editId === id;
                const removing = id !== null && delId === id;
                return (
                  <Fragment key={id ?? p.date}>
                    <tr className="border-b border-hairline/60 last:border-0">
                      <td className="whitespace-nowrap py-1.5 pr-3">
                        {editing ? <Input type="date" max={today} value={editDate} onChange={(e) => setEditDate(e.target.value)} aria-label="Weighing date" className="w-40 py-1" /> : fullDate(p.date)}
                      </td>
                      <td className="whitespace-nowrap py-1.5 pr-3 font-medium text-ink">
                        {editing ? <Input type="number" inputMode="decimal" min="1" step="0.1" value={editKg} onChange={(e) => setEditKg(e.target.value)} aria-label="Weight in kg" className="w-28 py-1" /> : kg(p.weight_kg, 2)}
                      </td>
                      <td className="whitespace-nowrap py-1.5 pr-3 text-muted">{p.change_kg == null ? "-" : `${p.change_kg > 0 ? "+" : ""}${p.change_kg} kg`}</td>
                      <td className="whitespace-nowrap py-1.5 pr-3">{p.adg == null ? "-" : <>{p.adg.toFixed(2)} <span className={`ml-1 rounded-full px-2 py-0.5 text-xs ${BAND_CHIP[p.band!]}`}>{BAND_LABEL[p.band!]}</span></>}</td>
                      {canChange && (
                        <td className="whitespace-nowrap py-1.5 text-right">
                          {id === null ? null : editing ? (
                            <span className="inline-flex gap-3">
                              <button type="button" disabled={busy || !(Number(editKg) > 0) || !editDate}
                                onClick={() => correct.mutate({ id, weight: Number(editKg), date: editDate })}
                                className="rounded-md bg-forest px-3 py-1 text-xs font-medium text-paper hover:bg-forest-dark disabled:opacity-50">Save</button>
                              <button type="button" disabled={busy} onClick={() => { setEditId(null); setRowErr(null); }} className="text-xs text-muted hover:underline">Cancel</button>
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1">
                              <button type="button" disabled={busy} title="Edit weight" aria-label={`Edit the weight of ${fullDate(p.date)}`}
                                className="rounded p-1 text-muted transition-colors hover:bg-hairline/50 hover:text-forest disabled:opacity-50"
                                onClick={() => { setEditId(id); setEditKg(String(p.weight_kg)); setEditDate(p.date); setDelId(null); setRowErr(null); }}><PencilIcon /></button>
                              <button type="button" disabled={busy} title="Delete weight" aria-label={`Delete the weight of ${fullDate(p.date)}`}
                                className="rounded p-1 text-muted transition-colors hover:bg-clay/10 hover:text-clay disabled:opacity-50"
                                onClick={() => { setDelId(id); setDelReason(""); setEditId(null); setRowErr(null); }}><TrashIcon /></button>
                            </span>
                          )}
                        </td>
                      )}
                    </tr>
                    {removing && (
                      <tr className="border-b border-hairline/60 bg-clay/5">
                        <td colSpan={5} className="py-2 pr-3">
                          <p className="text-sm text-ink">Remove the {kg(p.weight_kg, 2)} weight of {fullDate(p.date)}? It will stop counting towards gain, charts and reports. It is kept in the animal&apos;s history.</p>
                          <div className="mt-2 flex flex-wrap items-center gap-2">
                            <Input value={delReason} onChange={(e) => setDelReason(e.target.value)} maxLength={200} placeholder="Reason (optional), e.g. test weight" aria-label="Reason for removing this weight" className="w-72 py-1" />
                            <button type="button" disabled={busy} onClick={() => remove.mutate({ id: id!, reason: delReason })}
                              className="rounded-md bg-clay px-3 py-1 text-xs font-medium text-paper hover:opacity-90 disabled:opacity-50">Remove weight</button>
                            <button type="button" disabled={busy} onClick={() => { setDelId(null); setRowErr(null); }} className="text-xs text-muted hover:underline">Keep it</button>
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function Fact({ label, value, hint, extra }: { label: string; value: string; hint?: string; extra?: string }) {
  return (
    <div>
      <dt className="text-xs uppercase tracking-wider text-muted">{label}</dt>
      <dd className="text-base font-medium text-ink">{value}</dd>
      {hint && <p className="text-xs text-muted">{hint}</p>}
      {extra && <p className="text-xs text-muted">{extra}</p>}
    </div>
  );
}

const iconProps = { width: 16, height: 16, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.75, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true } as const;

function PencilIcon() {
  return <svg {...iconProps}><path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z" /><path d="m15 5 4 4" /></svg>;
}

function TrashIcon() {
  return <svg {...iconProps}><path d="M3 6h18" /><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6" /><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2" /><path d="M10 11v6" /><path d="M14 11v6" /></svg>;
}
