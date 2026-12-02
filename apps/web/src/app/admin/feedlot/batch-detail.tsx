"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, EmptyState, ErrorState, Input, Modal, Select, StatusBadge, Textarea } from "@/components/ui";
import { Can } from "@/components/can";
import { TagRowsEditor } from "@/components/tag-rows-editor";
import { apiFetch } from "@/lib/api";
import { analyseTagRows, blankTagRows, type TagRow } from "@/lib/tag-rows";
import { formatDate } from "@/lib/format";
import {
  ActiveAnimal, BatchAnimalExit, errMsg, IntakeBatch, IntakeBatchAnimal, IntakeBatchAnimals, kes, MONEY_KEYS, SaleBatch,
  SaleBatchAnimal, SaleBatchAnimals,
} from "./shared";

interface Customer { id: string; name: string }
const TH = "px-2 py-2 text-left text-xs font-medium uppercase tracking-wider text-muted";
const TD = "px-2 py-2";

function exitLabel(x: BatchAnimalExit): string {
  const when = formatDate(x.exit_date);
  if (x.exit_type === "sold") return `Sold${x.sale_batch_number ? ` · Sale ${x.sale_batch_number}` : ""} · ${when}`;
  return `${x.exit_type === "died" ? "Died" : "Culled"} · ${when}`;
}

/** Ask for a reason, then reverse a sale / cull / death (puts the animal back on the farm). */
function ReverseExitDialog({ target, onClose }: { target: { exitId: string; tag: string; type: string; amount: number; credit?: boolean } | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<{ worksheet_warning?: boolean; ledger: string } | null>(null);
  const reverse = useMutation({
    mutationFn: () => apiFetch<{ worksheet_warning?: boolean; ledger: string }>(`/api/v1/feedlot/exits/${target!.exitId}/reverse`, { method: "POST", body: JSON.stringify({ reason }) }),
    onSuccess: (d) => { setDone(d); setError(null); MONEY_KEYS.forEach((k) => qc.invalidateQueries({ queryKey: [k] })); },
    onError: (e) => setError(errMsg(e, "Could not reverse it")),
  });
  const close = () => { setReason(""); setError(null); setDone(null); onClose(); };
  const isSale = target?.type === "sold";
  return (
    <Modal open={!!target} onClose={close} title={isSale ? `Reverse the sale of ${target?.tag}` : `Reverse ${target?.type === "died" ? "the death" : "the cull"} of ${target?.tag}`}>
      {done ? (
        <div className="space-y-3 text-sm">
          <p className="font-medium text-forest">{target?.tag} is back on the farm.</p>
          {done.worksheet_warning && <p className="text-xs text-clay">If this animal is still listed as sold in your worksheet, importing or syncing that worksheet again will record the exit again. Update the worksheet too.</p>}
          <Button onClick={close}>Done</Button>
        </div>
      ) : (
        <div className="space-y-3">
          {error && <ErrorState message={error} />}
          <p className="text-sm text-muted">
            {isSale
              ? `The animal returns to active and the sale (KES ${kes(target?.amount)}) leaves the sale batch. The ledger is never edited: ${target?.credit ? "the charge on the customer's account is cancelled" : "an offsetting entry cancels the income"}, dated today, so the history stays honest.`
              : "The animal returns to active. Its cost goes back to being a live animal's cost instead of a loss."}
          </p>
          <Textarea label="Why is it being reversed? (required)" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. wrong animal selected" />
          <div className="flex gap-2">
            <Button disabled={reason.trim().length < 3 || reverse.isPending} onClick={() => reverse.mutate()}>{reverse.isPending ? "Reversing…" : "Reverse"}</Button>
            <Button variant="ghost" onClick={close}>Cancel</Button>
          </div>
        </div>
      )}
    </Modal>
  );
}

// ------------------------------------------------------------------------------------------ intake batch
export function IntakeBatchDetail({ batch, allBatches, onClose, onAddAnimals }: { batch: IntakeBatch | null; allBatches: IntakeBatch[]; onClose: () => void; onAddAnimals: (b: IntakeBatch) => void }) {
  const qc = useQueryClient();
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [mode, setMode] = useState<"" | "move" | "remove" | "edit">("");
  const [target, setTarget] = useState("");
  const [reason, setReason] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [reverseFor, setReverseFor] = useState<{ exitId: string; tag: string; type: string; amount: number } | null>(null);
  const q = useQuery<IntakeBatchAnimals>({
    queryKey: ["feedlot", "intake-animals", batch?.id], enabled: !!batch,
    queryFn: () => apiFetch<IntakeBatchAnimals>(`/api/v1/feedlot/intake-batches/${batch!.id}/animals`),
  });
  const others = allBatches.filter((b) => b.id !== batch?.id);
  const animals = q.data?.animals ?? [];
  const refresh = () => MONEY_KEYS.forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
  const reset = () => { setPicked(new Set()); setMode(""); setTarget(""); setReason(""); };
  const toggle = (id: string) => setPicked((p) => { const n = new Set(p); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const allIds = animals.map((a) => a.animal_id);

  const act = useMutation({
    mutationFn: () => mode === "move"
      ? apiFetch<{ moved: number; note?: string | null; results: { tag?: string; status: string }[] }>(`/api/v1/feedlot/intake-batches/${batch!.id}/transfer`,
          { method: "POST", body: JSON.stringify({ to_batch_id: target, animal_ids: [...picked], reason: reason || undefined }) })
      : apiFetch<{ removed: number; results: { tag?: string; status: string; detail?: string }[] }>(`/api/v1/feedlot/intake-batches/${batch!.id}/remove-animals`,
          { method: "POST", body: JSON.stringify({ animal_ids: [...picked], reason: reason || undefined }) }),
    onSuccess: (d: any) => {
      const skipped = (d.results as { tag?: string; status: string; detail?: string }[]).filter((r) => !["moved", "removed"].includes(r.status));
      const n = d.moved ?? d.removed ?? 0;
      setMsg({ ok: skipped.length === 0, text: `${n} animal(s) ${mode === "move" ? "moved" : "taken out of this batch"}.${skipped.length ? ` Skipped: ${skipped.map((s) => `${s.tag ?? "?"} (${s.status.replace(/_/g, " ")})`).join(", ")}.` : ""}${d.note ? ` ${d.note}` : ""}` });
      reset(); refresh();
    },
    onError: (e) => setMsg({ ok: false, text: errMsg(e, "Could not complete that") }),
  });

  return (
    <Modal open={!!batch} onClose={() => { reset(); setMsg(null); onClose(); }} title={batch ? `${batch.name} · animals` : ""} size="xl">
      {batch && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <p className="text-muted">
              {formatDate(batch.delivered_on)}{batch.source ? ` · ${batch.source}` : ""} · <b className="text-ink">{q.data?.head_registered ?? batch.head_registered}</b> of {batch.head_purchased} added ·{" "}
              <b className="text-ink">{q.data?.head_on_farm ?? "-"}</b> on the farm · <b className="text-ink">{q.data?.head_exited ?? "-"}</b> left · KES {kes(batch.landed_cost_per_head)} / head
            </p>
            <Can permission="feedlot.manage">
              <div className="flex gap-2">
                <Button variant="ghost" onClick={() => { setMsg(null); setMode(mode === "edit" ? "" : "edit"); }}>Edit batch</Button>
                <Button variant="ghost" onClick={() => onAddAnimals(batch)}>Add animals</Button>
              </div>
            </Can>
          </div>
          {msg && <p className={`text-sm ${msg.ok ? "text-forest" : "text-clay"}`}>{msg.text}</p>}
          {mode === "edit" && <EditIntakeBatch batch={batch} onDone={(t) => { setMode(""); setMsg({ ok: true, text: t }); refresh(); }} />}
          {q.error && <ErrorState message={errMsg(q.error, "Could not load the animals")} />}
          {q.data && animals.length === 0 && <EmptyState title="No animals in this batch yet" body="Use “Add animals” to register them with their entry weights." />}

          {animals.length > 0 && (
            <>
              <Can permission="feedlot.manage">
                <div className="flex flex-wrap items-center gap-2 rounded-md border border-hairline bg-white/60 px-3 py-2 text-sm">
                  <span className="text-muted">{picked.size} selected</span>
                  <Button variant="ghost" disabled={!animals.length} onClick={() => setPicked(picked.size === animals.length ? new Set() : new Set(allIds))}>{picked.size === animals.length ? "Clear" : "Select all"}</Button>
                  <Button variant="ghost" disabled={!picked.size || !others.length} onClick={() => { setMsg(null); setMode("move"); }}>Move to another batch…</Button>
                  <Button variant="ghost" disabled={!picked.size} onClick={() => { setMsg(null); setMode("remove"); }}>Take out of this batch…</Button>
                </div>
                {(mode === "move" || mode === "remove") && picked.size > 0 && (
                  <div className="space-y-2 rounded-md border border-brass/40 bg-brass/5 p-3 text-sm">
                    {mode === "move" ? (
                      <>
                        <p>Move <b>{picked.size}</b> animal(s) into the batch below. They take that batch's delivery date and cost per head, exactly as if they had been registered there.</p>
                        <Select label="Move to" value={target} onChange={(e) => setTarget(e.target.value)}>
                          <option value="">Choose a batch…</option>
                          {others.map((b) => <option key={b.id} value={b.id}>{b.name} · {formatDate(b.delivered_on)} · KES {kes(b.landed_cost_per_head)}/head</option>)}
                        </Select>
                      </>
                    ) : (
                      <p>Take <b>{picked.size}</b> animal(s) out of {batch.name}. They stay in the Livestock register with all their history; they just stop being part of this batch. Animals that have already left must have that exit reversed first.</p>
                    )}
                    <Input label="Reason (optional)" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. registered in the wrong batch" />
                    <div className="flex gap-2">
                      <Button disabled={act.isPending || (mode === "move" && !target)} onClick={() => act.mutate()}>{act.isPending ? "Working…" : mode === "move" ? "Move animals" : "Take out"}</Button>
                      <Button variant="ghost" onClick={() => setMode("")}>Cancel</Button>
                    </div>
                  </div>
                )}
              </Can>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead><tr className="border-b border-hairline"><th className={TH} /><th className={TH}>Tag</th><th className={TH}>Status</th><th className={`${TH} text-right`}>Entry kg</th><th className={`${TH} text-right`}>Now kg</th><th className={TH}>Exit</th><th className={TH} /></tr></thead>
                  <tbody>
                    {animals.map((a: IntakeBatchAnimal) => (
                      <tr key={a.animal_id} className="border-b border-hairline/60">
                        <td className={TD}><Can permission="feedlot.manage"><input type="checkbox" aria-label={`Select ${a.tag}`} checked={picked.has(a.animal_id)} onChange={() => toggle(a.animal_id)} /></Can></td>
                        <td className={`${TD} font-mono`}>{a.tag}</td>
                        <td className={TD}><StatusBadge status={a.status} /></td>
                        <td className={`${TD} text-right`}>{a.entry_weight_kg ?? "-"}</td>
                        <td className={`${TD} text-right`}>{a.current_weight_kg ?? "-"}</td>
                        <td className={`${TD} text-xs`}>{a.exit ? <>{exitLabel(a.exit)}{a.exit.exit_type === "sold" && <div className="text-muted">KES {kes(a.exit.amount)}</div>}</> : <span className="text-muted">on the farm</span>}</td>
                        <td className={`${TD} text-right`}>
                          {a.exit && (
                            <Can permission={a.exit.exit_type === "sold" ? "livestock.sell" : "feedlot.manage"}>
                              <Button variant="ghost" onClick={() => setReverseFor({ exitId: a.exit!.exit_id, tag: a.tag, type: a.exit!.exit_type, amount: a.exit!.amount })}>Reverse exit</Button>
                            </Can>)}
                        </td>
                      </tr>))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      )}
      <ReverseExitDialog target={reverseFor} onClose={() => setReverseFor(null)} />
    </Modal>
  );
}

function EditIntakeBatch({ batch, onDone }: { batch: IntakeBatch; onDone: (msg: string) => void }) {
  const [f, setF] = useState({
    name: batch.name, delivered_on: batch.delivered_on, source: batch.source ?? "", sex_class: batch.sex_class, head_purchased: String(batch.head_purchased),
    target: batch.target_weight_kg != null ? String(Number(batch.target_weight_kg)) : "", days: batch.target_days != null ? String(batch.target_days) : "",
  });
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () => apiFetch(`/api/v1/feedlot/intake-batches/${batch.id}`, { method: "PATCH", body: JSON.stringify({
      name: f.name || undefined, delivered_on: f.delivered_on, source: f.source || null, sex_class: f.sex_class,
      head_purchased: Number(f.head_purchased) || 0,
      target_weight_kg: f.target ? f.target : null, target_days: f.days ? Number(f.days) : null }) }),
    onSuccess: () => onDone("Batch details saved."),
    onError: (e) => setError(errMsg(e, "Could not save")),
  });
  return (
    <div className="space-y-3 rounded-md border border-hairline bg-white/60 p-3">
      {error && <ErrorState message={error} />}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3">
        <Input label="Name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
        <Input label="Delivered on" type="date" value={f.delivered_on} onChange={(e) => setF({ ...f, delivered_on: e.target.value })} />
        <Input label="Source" value={f.source} onChange={(e) => setF({ ...f, source: e.target.value })} />
        <Select label="Animal class" value={f.sex_class} onChange={(e) => setF({ ...f, sex_class: e.target.value })}>
          {["bull", "steer", "heifer", "mixed"].map((c) => <option key={c} value={c}>{c}</option>)}
        </Select>
        <Input label="Head purchased" type="number" min="0" value={f.head_purchased} onChange={(e) => setF({ ...f, head_purchased: e.target.value })} />
        <Input label="Target weight (kg)" type="number" min="1" step="0.5" value={f.target} onChange={(e) => setF({ ...f, target: e.target.value })} />
        <Input label="Target days on farm" type="number" min="1" value={f.days} onChange={(e) => setF({ ...f, days: e.target.value })} />
      </div>
      <p className="text-xs text-muted">Costs are not edited here. Changing the delivery date or head count changes the cost per head shown for this batch.</p>
      <Button disabled={save.isPending || !f.delivered_on} onClick={() => save.mutate()}>{save.isPending ? "Saving…" : "Save changes"}</Button>
    </div>
  );
}

// -------------------------------------------------------------------------------------------- sale batch
export function SaleBatchDetail({ batch, allBatches, onClose }: { batch: SaleBatch | null; allBatches: SaleBatch[]; onClose: () => void }) {
  const qc = useQueryClient();
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [reverseFor, setReverseFor] = useState<{ exitId: string; tag: string; type: string; amount: number; credit?: boolean } | null>(null);
  const [editFor, setEditFor] = useState<SaleBatchAnimal | null>(null);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState(false);
  const q = useQuery<SaleBatchAnimals>({
    queryKey: ["feedlot", "sale-animals", batch?.id], enabled: !!batch,
    queryFn: () => apiFetch<SaleBatchAnimals>(`/api/v1/feedlot/sale-batches/${batch!.id}/animals`),
  });
  const refresh = () => MONEY_KEYS.forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
  const del = useMutation({
    mutationFn: () => apiFetch(`/api/v1/feedlot/sale-batches/${batch!.id}`, { method: "DELETE" }),
    onSuccess: () => { refresh(); onClose(); },
    onError: (e) => setMsg({ ok: false, text: errMsg(e, "Could not delete") }),
  });
  const animals = q.data?.animals ?? [];
  return (
    <Modal open={!!batch} onClose={() => { setMsg(null); setAdding(false); setEditing(false); onClose(); }} title={batch ? `Sale ${batch.batch_number} · animals` : ""} size="xl">
      {batch && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <p className="text-muted">
              {formatDate(batch.sold_on)}{batch.buyer_name ? ` · ${batch.buyer_name}` : ""} · {batch.price_per_kg ? `KES ${batch.price_per_kg}/kg` : "no price set"} ·{" "}
              <b className="text-ink">{q.data?.head_sold ?? batch.head_sold}</b> sold · {kes(q.data?.total_weight_kg)} kg · <b className="text-ink">KES {kes(q.data?.total_amount ?? batch.total_amount)}</b>
            </p>
            <Can permission="livestock.sell">
              <div className="flex gap-2">
                <Button variant="ghost" onClick={() => { setMsg(null); setEditing(!editing); }}>Edit batch</Button>
                <Button variant="ghost" onClick={() => { setMsg(null); setAdding(!adding); }}>Add animals to this sale</Button>
                {q.data && q.data.head_sold === 0 && <Button variant="ghost" disabled={del.isPending} onClick={() => del.mutate()}>Delete empty batch</Button>}
              </div>
            </Can>
          </div>
          {msg && <p className={`text-sm ${msg.ok ? "text-forest" : "text-clay"}`}>{msg.text}</p>}
          {editing && <EditSaleBatch batch={batch} onDone={() => { setEditing(false); setMsg({ ok: true, text: "Sale batch saved. Prices already recorded on animals are not changed." }); refresh(); }} />}
          {adding && <AddToSale batch={batch} onDone={(t) => { setMsg({ ok: true, text: t }); refresh(); }} />}
          {q.error && <ErrorState message={errMsg(q.error, "Could not load the sale")} />}
          {q.data && animals.length === 0 && <EmptyState title="No animals in this sale yet" body="Use “Add animals to this sale”, or record sales on the Sales & exits tab." />}
          {animals.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead><tr className="border-b border-hairline"><th className={TH}>Tag</th><th className={TH}>From batch</th><th className={`${TH} text-right`}>Weight kg</th><th className={`${TH} text-right`}>Price/kg</th><th className={`${TH} text-right`}>Amount</th><th className={TH}>Buyer</th><th className={TH}>Salesperson</th><th className={TH} /></tr></thead>
                <tbody>
                  {animals.map((a) => (
                    <tr key={a.exit_id} className="border-b border-hairline/60">
                      <td className={`${TD} font-mono`}>{a.tag}</td>
                      <td className={`${TD} text-xs`}>{a.intake_batch_name ?? "-"}</td>
                      <td className={`${TD} text-right`}>{a.exit_weight_kg ?? "-"}</td>
                      <td className={`${TD} text-right`}>{a.price_per_kg ?? "-"}</td>
                      <td className={`${TD} text-right`}>{kes(a.amount)}</td>
                      <td className={`${TD} text-xs`}>{a.customer_name ?? "Cash sale"}{a.settled_amount > 0 && <div className="text-muted">paid KES {kes(a.settled_amount)}</div>}</td>
                      <td className={`${TD} text-xs`}>{a.salesperson ?? "-"}</td>
                      <td className={`${TD} whitespace-nowrap text-right`}>
                        <Can permission="livestock.sell">
                          <div className="flex justify-end gap-1">
                            <Button variant="ghost" disabled={!!a.locked_reason} title={a.locked_reason ?? undefined} onClick={() => setEditFor(a)}>Edit</Button>
                            <Button variant="ghost" disabled={!!a.locked_reason} title={a.locked_reason ?? undefined}
                              onClick={() => setReverseFor({ exitId: a.exit_id, tag: a.tag, type: "sold", amount: a.amount, credit: a.payment === "credit" })}>Remove from sale</Button>
                          </div>
                        </Can>
                      </td>
                    </tr>))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
      <ReverseExitDialog target={reverseFor} onClose={() => setReverseFor(null)} />
      <EditSaleLine line={editFor} batches={allBatches} currentBatchId={batch?.id} onClose={() => setEditFor(null)} />
    </Modal>
  );
}

function EditSaleBatch({ batch, onDone }: { batch: SaleBatch; onDone: () => void }) {
  const [f, setF] = useState({ sold_on: batch.sold_on, price: batch.price_per_kg ?? "", buyer: batch.buyer_name ?? "" });
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () => apiFetch(`/api/v1/feedlot/sale-batches/${batch.id}`, { method: "PATCH", body: JSON.stringify({ sold_on: f.sold_on, price_per_kg: f.price || undefined, buyer_name: f.buyer || undefined }) }),
    onSuccess: onDone, onError: (e) => setError(errMsg(e, "Could not save")),
  });
  return (
    <div className="space-y-3 rounded-md border border-hairline bg-white/60 p-3">
      {error && <ErrorState message={error} />}
      <div className="grid grid-cols-3 gap-3">
        <Input label="Sale date" type="date" value={f.sold_on} onChange={(e) => setF({ ...f, sold_on: e.target.value })} />
        <Input label="Default price per kg" type="number" min="0" step="any" value={f.price} onChange={(e) => setF({ ...f, price: e.target.value })} />
        <Input label="Buyer" value={f.buyer} onChange={(e) => setF({ ...f, buyer: e.target.value })} />
      </div>
      <p className="text-xs text-muted">This changes the batch's date and default price for animals added later. To change an animal already in the sale, use Edit on its row, so the ledger is corrected properly.</p>
      <Button disabled={save.isPending} onClick={() => save.mutate()}>{save.isPending ? "Saving…" : "Save changes"}</Button>
    </div>
  );
}

/** Add animals that are still on the farm to this sale batch (same entry as the Sales & exits tab). */
function AddToSale({ batch, onDone }: { batch: SaleBatch; onDone: (text: string) => void }) {
  const [customerId, setCustomerId] = useState("");
  const [salesperson, setSalesperson] = useState("");
  const [rows, setRows] = useState<TagRow[]>(() => blankTagRows());
  const [attempted, setAttempted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const perf = useQuery<{ animals: ActiveAnimal[] }>({ queryKey: ["feedlot", "performance"], queryFn: () => apiFetch<{ animals: ActiveAnimal[] }>("/api/v1/feedlot/performance") });
  const customers = useQuery<Customer[]>({ queryKey: ["customers"], queryFn: () => apiFetch<Customer[]>("/api/v1/customers") });
  const known = useMemo(() => new Set((perf.data?.animals ?? []).filter((a) => a.status === "active").map((a) => a.tag)), [perf.data]);
  const price = batch.price_per_kg ? Number(batch.price_per_kg) : null;
  const analysis = useMemo(() => analyseTagRows(rows, { allowPrice: true }), [rows]);
  const preview = analysis.entries.map((r) => ({ ...r, price: r.price ?? price, unknown: !known.has(r.tag) }));
  const blocked = !preview.length || analysis.blocking > 0 || preview.some((r) => r.unknown || r.price == null);
  const byTag = new Map(preview.map((r) => [r.tag, r]));
  const sell = useMutation({
    mutationFn: () => apiFetch<{ sold: number; results: { animal: string; status: string; detail?: string }[] }>(`/api/v1/feedlot/sale-batches/${batch.id}/sales`, { method: "POST", body: JSON.stringify({
      entries: preview.map((r) => ({ animal_number: r.tag, exit_weight_kg: r.weight, price_per_kg: r.price ?? undefined, customer_id: customerId || undefined, salesperson: salesperson || undefined })) }) }),
    onSuccess: (d) => {
      const bad = d.results.filter((r) => r.status !== "sold");
      setRows(blankTagRows()); setAttempted(false); setError(null);
      onDone(`${d.sold} animal(s) added to the sale.${bad.length ? ` Skipped: ${bad.map((r) => `${r.animal} (${r.status})`).join(", ")}.` : ""}`);
    },
    onError: (e) => setError(errMsg(e, "Could not record the sales")),
  });
  return (
    <div className="space-y-3 rounded-md border border-hairline bg-white/60 p-3">
      {error && <ErrorState message={error} />}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        <Select label="Customer (credit sale)" value={customerId} onChange={(e) => setCustomerId(e.target.value)}>
          <option value="">Cash sale / no customer</option>
          {(customers.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </Select>
        <Input label="Salesperson" value={salesperson} onChange={(e) => setSalesperson(e.target.value)} />
      </div>
      <TagRowsEditor
        idPrefix="sbadd" rows={rows} setRows={setRows} analysis={analysis} allowPrice
        weightLabel="Sale weight (kg)" weightPlaceholder="e.g. 324" priceLabel="Price per kg" pricePlaceholder={price ? `${price} (batch)` : "required"}
        pasteHelp="One animal per line: tag, sale weight (kg), optional price per kg (for example A02 331 335)."
        showAllProblems={attempted}
        rowNote={(entry) => {
          const r = byTag.get(entry.tag);
          if (!r) return null;
          if (r.unknown) return { text: "not an active animal", error: true };
          if (r.price == null) return { text: "no price: type one", error: true };
          return { text: `KES ${kes(r.weight * r.price)}` };
        }}
      />
      <Button disabled={sell.isPending || !preview.length} onClick={() => {
        if (blocked) { setAttempted(true); setError("Fix the highlighted rows (or clear them) before adding to the sale."); return; }
        sell.mutate();
      }}>{sell.isPending ? "Saving…" : `Add ${preview.length || ""} to this sale`}</Button>
    </div>
  );
}

/** Change one sold animal: weight, price, buyer, salesperson, or move it to another sale batch. The ledger is corrected, never edited. */
function EditSaleLine({ line, batches, currentBatchId, onClose }: { line: SaleBatchAnimal | null; batches: SaleBatch[]; currentBatchId?: string; onClose: () => void }) {
  const qc = useQueryClient();
  const customers = useQuery<Customer[]>({ queryKey: ["customers"], queryFn: () => apiFetch<Customer[]>("/api/v1/customers"), enabled: !!line });
  const [f, setF] = useState({ weight: "", price: "", customer: "", salesperson: "", batch: "", reason: "" });
  const [error, setError] = useState<string | null>(null);
  const [seen, setSeen] = useState<string | null>(null);
  if (line && seen !== line.exit_id) {
    setSeen(line.exit_id);
    setF({ weight: String(line.exit_weight_kg ?? ""), price: String(line.price_per_kg ?? ""), customer: line.customer_id ?? "", salesperson: line.salesperson ?? "", batch: currentBatchId ?? "", reason: "" });
    setError(null);
  }
  const save = useMutation({
    mutationFn: () => {
      const body: Record<string, unknown> = { reason: f.reason };
      if (Number(f.weight) !== line!.exit_weight_kg) body.exit_weight_kg = Number(f.weight);
      if (Number(f.price) !== line!.price_per_kg) body.price_per_kg = Number(f.price);
      if ((f.customer || null) !== line!.customer_id) body.customer_id = f.customer || null;
      if ((f.salesperson || null) !== line!.salesperson) body.salesperson = f.salesperson || null;
      if (f.batch !== currentBatchId) body.sale_batch_id = f.batch || null;
      return apiFetch(`/api/v1/feedlot/exits/${line!.exit_id}`, { method: "PATCH", body: JSON.stringify(body) });
    },
    onSuccess: () => { MONEY_KEYS.forEach((k) => qc.invalidateQueries({ queryKey: [k] })); setSeen(null); onClose(); },
    onError: (e) => setError(errMsg(e, "Could not save the change")),
  });
  const amount = Number(f.weight) * Number(f.price);
  const moving = !!line && f.batch !== currentBatchId;
  return (
    <Modal open={!!line} onClose={() => { setSeen(null); onClose(); }} title={`Edit the sale of ${line?.tag ?? ""}`}>
      {line && (
        <div className="space-y-3">
          {error && <ErrorState message={error} />}
          <div className="grid grid-cols-2 gap-3">
            <Input label="Sale weight (kg)" type="number" min="0" step="any" value={f.weight} onChange={(e) => setF({ ...f, weight: e.target.value })} />
            <Input label="Price per kg (KES)" type="number" min="0" step="any" value={f.price} onChange={(e) => setF({ ...f, price: e.target.value })} />
          </div>
          <Select label="Buyer" value={f.customer} onChange={(e) => setF({ ...f, customer: e.target.value })}>
            <option value="">Cash sale / no customer</option>
            {(customers.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </Select>
          <Input label="Salesperson" value={f.salesperson} onChange={(e) => setF({ ...f, salesperson: e.target.value })} />
          <Select label="Sale batch" value={f.batch} onChange={(e) => setF({ ...f, batch: e.target.value })}>
            {batches.map((b) => <option key={b.id} value={b.id}>Sale {b.batch_number} · {formatDate(b.sold_on)}</option>)}
          </Select>
          {moving && <p className="text-xs text-muted">Moving it makes the sale date the new batch's date. Check the price: it is kept unless you change it.</p>}
          <p className="text-sm">New amount: <b>KES {kes(Number.isFinite(amount) ? amount : null)}</b>. If the money changes, the old sale is cancelled in the ledger and the new one recorded, dated on the sale day.</p>
          <Textarea label="Why is it being changed? (required)" rows={2} value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} />
          <div className="flex gap-2">
            <Button disabled={save.isPending || f.reason.trim().length < 3 || !(Number(f.weight) > 0) || !(Number(f.price) > 0)} onClick={() => save.mutate()}>{save.isPending ? "Saving…" : "Save change"}</Button>
            <Button variant="ghost" onClick={() => { setSeen(null); onClose(); }}>Cancel</Button>
          </div>
        </div>
      )}
    </Modal>
  );
}
