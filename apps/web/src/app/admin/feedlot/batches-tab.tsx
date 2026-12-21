"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, EmptyState, ErrorState, Input, Modal, Select } from "@/components/ui";
import { apiFetch } from "@/lib/api";
import { TagRowsEditor } from "@/components/tag-rows-editor";
import { analyseTagRows, blankTagRows, type TagRow } from "@/lib/tag-rows";
import { errMsg, FarmOption, IntakeBatch, kes, SaleBatch, todayIso } from "./shared";
import { IntakeBatchDetail, SaleBatchDetail } from "./batch-detail";
import { useCycle } from "@/lib/cycle-context";
import { formatDate } from "@/lib/format";

interface RegisterResult { created: number; results: { animal_number: string; status: string; detail?: string }[] }

export function BatchesTab() {
  const qc = useQueryClient();
  const { current, cycles, cyclesLoading } = useCycle();
  const pickable = cycles.filter((c) => c.status !== "closed");
  const [intakeOpen, setIntakeOpen] = useState(false);
  const [saleOpen, setSaleOpen] = useState(false);
  const [addFor, setAddFor] = useState<IntakeBatch | null>(null);
  const [viewIntake, setViewIntake] = useState<string | null>(null);   // ids: the panels read the live list, so they never go stale
  const [viewSale, setViewSale] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reg, setReg] = useState<RegisterResult | null>(null);
  const [rows, setRows] = useState<TagRow[]>(() => blankTagRows());
  const [attempted, setAttempted] = useState(false);
  const [ib, setIb] = useState({ delivered_on: todayIso(), farm_id: "", source: "", sex_class: "bull", head_purchased: "", purchase_cost: "", transport_cost: "", other_fees: "", handlers_cost: "", target: "", days: "", cycle: "" });
  const [sb, setSb] = useState({ sold_on: todayIso(), price_per_kg: "", buyer_name: "" });

  const farms = useQuery<FarmOption[]>({ queryKey: ["farms"], queryFn: () => apiFetch<FarmOption[]>("/api/v1/farms") });
  const intake = useQuery<IntakeBatch[]>({ queryKey: ["feedlot", "batches"], queryFn: () => apiFetch<IntakeBatch[]>("/api/v1/feedlot/intake-batches") });
  const sales = useQuery<SaleBatch[]>({ queryKey: ["feedlot", "sale-batches"], queryFn: () => apiFetch<SaleBatch[]>("/api/v1/feedlot/sale-batches") });
  const refresh = () => qc.invalidateQueries({ queryKey: ["feedlot"] });
  // Both lists (and the cycle names on the intake rows) appear in the same moment. They come from separate requests that finish at
  // different times, so until every one has answered for the first time both cards show "Loading…". A list that fails still ends the
  // wait (isPending is false on error) and shows its own error; a refresh after saving keeps the current rows on screen throughout.
  const settling = intake.isPending || sales.isPending || cyclesLoading;

  const money = (v: string) => (v === "" ? "0" : v);
  const makeIntake = useMutation({
    mutationFn: () => apiFetch("/api/v1/feedlot/intake-batches", { method: "POST", body: JSON.stringify({
      delivered_on: ib.delivered_on, farm_id: ib.farm_id || undefined, source: ib.source || undefined, sex_class: ib.sex_class,
      head_purchased: Number(ib.head_purchased) || 0, purchase_cost: money(ib.purchase_cost), transport_cost: money(ib.transport_cost),
      other_fees: money(ib.other_fees), handlers_cost: money(ib.handlers_cost),
      target_weight_kg: ib.target ? ib.target : undefined,
      target_days: ib.days ? Number(ib.days) : undefined,
      production_cycle_id: ib.cycle || null }) }),     // explicit (null = deliberately no cycle), so the header filter never overrides this choice
    onSuccess: () => { refresh(); setIntakeOpen(false); setError(null); },
    onError: (e) => setError(errMsg(e, "Could not create the batch")),
  });
  const makeSale = useMutation({
    mutationFn: () => apiFetch("/api/v1/feedlot/sale-batches", { method: "POST", body: JSON.stringify({
      sold_on: sb.sold_on, price_per_kg: sb.price_per_kg || undefined, buyer_name: sb.buyer_name || undefined }) }),
    onSuccess: () => { refresh(); setSaleOpen(false); setError(null); },
    onError: (e) => setError(errMsg(e, "Could not create the sale batch")),
  });
  // One row per animal: Tag | Entry weight (same entry style as the weigh-day form).
  const analysis = useMemo(() => analyseTagRows(rows), [rows]);
  const register = useMutation({
    mutationFn: () => apiFetch<RegisterResult>(`/api/v1/feedlot/intake-batches/${addFor?.id}/animals`, { method: "POST", body: JSON.stringify({
      animals: analysis.entries.map((r) => ({ animal_number: r.tag, entry_weight_kg: r.weight })) }) }),
    onSuccess: (d) => { setReg(d); setError(null); setRows(blankTagRows()); setAttempted(false); refresh(); qc.invalidateQueries({ queryKey: ["livestock"] }); },
    onError: (e) => setError(errMsg(e, "Could not add the animals")),
  });

  const perHead = Number(ib.head_purchased) > 0
    ? (Number(money(ib.purchase_cost)) + Number(money(ib.transport_cost)) + Number(money(ib.other_fees)) + Number(money(ib.handlers_cost))) / Number(ib.head_purchased) : null;

  return (
    <div className="grid gap-6 xl:grid-cols-2">
      <Card>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="font-display text-lg text-forest">Intake batches</h2>
          <Button onClick={() => { setError(null); setIb({ ...ib, farm_id: ib.farm_id || farms.data?.[0]?.id || "", cycle: current && current.status !== "closed" ? current.id : "" }); setIntakeOpen(true); }}>+ New intake batch</Button>
        </div>
        {settling && <p className="text-sm text-muted">Loading…</p>}
        {!settling && intake.error && <ErrorState message={errMsg(intake.error, "Failed to load batches")} />}
        {!settling && intake.data && intake.data.length === 0 && <EmptyState title="No intake batches" body="Create one when a group of animals arrives, then add the animals with their entry weights." />}
        <div className="text-sm max-h-[calc(100vh-10rem)] min-h-[16rem] overflow-y-auto pr-1">
          {(settling ? [] : intake.data ?? []).map((b) => (
            <div key={b.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-hairline/60 py-2">
              <div className="min-w-[11rem] flex-1">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1 font-medium">
                  <button type="button" className="whitespace-nowrap text-left hover:text-brass hover:underline" title="Open this batch" onClick={() => setViewIntake(b.id)}>{b.name}</button>
                  {b.production_cycle_id && <span className="whitespace-nowrap rounded-full border border-forest/30 bg-forest/10 px-2 py-0.5 text-[11px] font-normal text-forest">{cycles.find((c) => c.id === b.production_cycle_id)?.name ?? "cycle"}</span>}
                </div>
                <div className="text-xs text-muted">{formatDate(b.delivered_on)}{b.source ? ` · ${b.source}` : ""} · {b.sex_class}{b.target_weight_kg ? ` · target ${Number(b.target_weight_kg)} kg` : ""}</div>
              </div>
              <div className="whitespace-nowrap text-right text-xs">{b.head_registered} of {b.head_purchased} added<div className="text-muted">KES {kes(b.landed_cost_per_head)} / head</div></div>
              <div className="flex shrink-0 gap-1 whitespace-nowrap"><Button variant="ghost" onClick={() => setViewIntake(b.id)}>Manage</Button><Button variant="ghost" onClick={() => { setError(null); setReg(null); setRows(blankTagRows()); setAttempted(false); setAddFor(b); }}>Add animals</Button></div>
            </div>))}
        </div>
      </Card>

      <Card>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="font-display text-lg text-forest">Sale batches</h2>
          <Button onClick={() => { setError(null); setSaleOpen(true); }}>+ New sale batch</Button>
        </div>
        {settling && <p className="text-sm text-muted">Loading…</p>}
        {!settling && sales.error && <ErrorState message={errMsg(sales.error, "Failed to load sale batches")} />}
        {!settling && sales.data && sales.data.length === 0 && <EmptyState title="No sale batches" body="A sale batch is one dispatch day. Create it, then record the animals sold on the Sales & exits tab." />}
        <div className="overflow-x-auto max-h-[calc(100vh-14rem)] min-h-[16rem] overflow-y-auto pr-1"><table className="w-full text-sm"><tbody>
          {(settling ? [] : sales.data ?? []).map((b) => (
            <tr key={b.id} className="border-b border-hairline/60">
              <td className="py-2"><div className="font-medium"><button type="button" className="text-left hover:text-brass hover:underline" title="Open this sale" onClick={() => setViewSale(b.id)}>Sale {b.batch_number}</button></div><div className="text-xs text-muted">{formatDate(b.sold_on)}{b.buyer_name ? ` · ${b.buyer_name}` : ""}</div></td>
              <td className="text-right text-xs">{b.price_per_kg ? `KES ${b.price_per_kg}/kg` : "no price set"}</td>
              <td className="text-right text-xs">{b.head_sold} sold<div className="text-muted">KES {kes(b.total_amount)}</div></td>
              <td className="text-right"><Button variant="ghost" onClick={() => setViewSale(b.id)}>Manage</Button></td>
            </tr>))}
        </tbody></table></div>
      </Card>

      <Modal open={intakeOpen} onClose={() => setIntakeOpen(false)} title="New intake batch">
        <div className="space-y-3">
          {error && <ErrorState message={error} />}
          <div className="grid grid-cols-2 gap-3">
            <Input label="Delivered on" type="date" value={ib.delivered_on} onChange={(e) => setIb({ ...ib, delivered_on: e.target.value })} />
            <Select label="Sub-farm" value={ib.farm_id} onChange={(e) => setIb({ ...ib, farm_id: e.target.value })}>
              <option value="">Choose…</option>{(farms.data ?? []).map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
            </Select>
            <Input label="Source (e.g. Isiolo)" value={ib.source} onChange={(e) => setIb({ ...ib, source: e.target.value })} />
            <Select label="Animal class" value={ib.sex_class} onChange={(e) => setIb({ ...ib, sex_class: e.target.value })}>
              {["bull", "steer", "heifer", "mixed"].map((c) => <option key={c} value={c}>{c}</option>)}
            </Select>
          </div>
          {pickable.length > 0 && (
            <Select label="Production cycle" value={ib.cycle} onChange={(e) => setIb({ ...ib, cycle: e.target.value })}>
              <option value="">Not in a cycle (assign later)</option>
              {pickable.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.status})</option>)}
            </Select>)}
          <Input label="Head purchased" type="number" min="0" value={ib.head_purchased} onChange={(e) => setIb({ ...ib, head_purchased: e.target.value })} />
          <div className="grid grid-cols-2 gap-3">
            <Input label="Purchase cost (KES)" type="number" min="0" value={ib.purchase_cost} onChange={(e) => setIb({ ...ib, purchase_cost: e.target.value })} />
            <Input label="Transport (KES)" type="number" min="0" value={ib.transport_cost} onChange={(e) => setIb({ ...ib, transport_cost: e.target.value })} />
            <Input label="Other fees (KES)" type="number" min="0" value={ib.other_fees} onChange={(e) => setIb({ ...ib, other_fees: e.target.value })} />
            <Input label="Handlers (KES)" type="number" min="0" value={ib.handlers_cost} onChange={(e) => setIb({ ...ib, handlers_cost: e.target.value })} />
          </div>
          <Input label="Target weight (kg, optional; blank = 400)" type="number" min="1" step="0.5" placeholder="e.g. 450" value={ib.target} onChange={(e) => setIb({ ...ib, target: e.target.value })} />
          <Input label="Target days on the farm (optional)" type="number" min="1" step="1" placeholder="e.g. 240" value={ib.days} onChange={(e) => setIb({ ...ib, days: e.target.value })} />
          <p className="-mt-2 text-xs text-muted">The weight at which animals in this batch are ready for market. The Weights page uses it to show readiness; you can change it there at any time.</p>
          {perHead != null && <p className="text-sm text-muted">Landed cost per head: <b className="text-forest">KES {kes(perHead)}</b>. Every animal added carries this as its buying price.</p>}
          <Button disabled={!ib.farm_id || !(Number(ib.head_purchased) > 0) || makeIntake.isPending} onClick={() => makeIntake.mutate()}>Create batch</Button>
        </div>
      </Modal>

      <Modal open={saleOpen} onClose={() => setSaleOpen(false)} title="New sale batch">
        <div className="space-y-3">
          {error && <ErrorState message={error} />}
          <Input label="Sale date" type="date" value={sb.sold_on} onChange={(e) => setSb({ ...sb, sold_on: e.target.value })} />
          <Input label="Price per kg liveweight (KES)" type="number" min="0" step="any" value={sb.price_per_kg} onChange={(e) => setSb({ ...sb, price_per_kg: e.target.value })} />
          <Input label="Buyer (optional)" value={sb.buyer_name} onChange={(e) => setSb({ ...sb, buyer_name: e.target.value })} />
          <Button disabled={makeSale.isPending} onClick={() => makeSale.mutate()}>Create sale batch</Button>
        </div>
      </Modal>

      <Modal open={!!addFor} onClose={() => setAddFor(null)} title={`Add animals to ${addFor?.name ?? ""}`} size="lg">
        <div className="space-y-3">
          {error && <ErrorState message={error} />}
          <TagRowsEditor
            idPrefix="add" rows={rows} setRows={setRows} analysis={analysis}
            weightLabel="Entry weight (kg)" weightPlaceholder="e.g. 210"
            pasteHelp="One animal per line: tag, then entry weight in kg (for example A01 210). Use a dot for decimals."
            showAllProblems={attempted} onEdit={() => setReg(null)}
          />
          <p className="text-xs text-muted">
            {analysis.entries.length} animal(s) ready{analysis.blocking > 0 && <span className="text-clay"> · {analysis.blocking} row(s) need a tag or a valid weight</span>}. Tags that already exist are skipped, never duplicated.
          </p>
          <Button disabled={(!analysis.entries.length && analysis.blocking === 0) || register.isPending} onClick={() => {
            if (analysis.blocking > 0) { setAttempted(true); setError("Some rows are missing a tag or a valid weight. Fix the highlighted rows, or clear them, then try again."); return; }
            register.mutate();
          }}>{register.isPending ? "Adding…" : "Add animals"}</Button>
          {reg && (
            <div className="border-t border-hairline pt-3 text-sm">
              <p className="font-medium text-forest">{reg.created} animal(s) added</p>
              {reg.results.filter((r) => r.status !== "created").map((r) => (
                <p key={r.animal_number} className="text-xs text-clay"><span className="font-mono">{r.animal_number}</span>: {r.status}{r.detail ? ` - ${r.detail}` : ""}</p>))}
            </div>
          )}
        </div>
      </Modal>

      <IntakeBatchDetail batch={(intake.data ?? []).find((b) => b.id === viewIntake) ?? null} allBatches={intake.data ?? []} onClose={() => setViewIntake(null)}
        onAddAnimals={(b) => { setViewIntake(null); setError(null); setReg(null); setRows(blankTagRows()); setAttempted(false); setAddFor(b); }} />
      <SaleBatchDetail batch={(sales.data ?? []).find((b) => b.id === viewSale) ?? null} allBatches={sales.data ?? []} onClose={() => setViewSale(null)} />
    </div>
  );
}