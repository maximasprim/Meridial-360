"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { Can } from "@/components/can";
import { Card, Button, Input, Select, Modal, ErrorState, EmptyState } from "@/components/ui";
import { Pill, errMsg, useAdvisorStatus } from "@/components/advisor-common";
import { apiFetch } from "@/lib/api";
import type { Feed, Profile, RationResult } from "@/lib/advisor-types";

const money = (n: number | null | undefined) => (n == null ? "" : new Intl.NumberFormat("en-KE", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n));
const th = "pb-2 font-medium";
const right = "text-right tabular-nums";

function useLibrary() {
  const feeds = useQuery<Feed[]>({ queryKey: ["advisor-feeds"], queryFn: () => apiFetch<Feed[]>("/api/v1/advisor/feeds") });
  const profiles = useQuery<Profile[]>({ queryKey: ["advisor-profiles"], queryFn: () => apiFetch<Profile[]>("/api/v1/advisor/ration-profiles") });
  return { feeds, profiles };
}

// -------------------------------------------------------------------------------------------- result display
export function RationResultView({ r }: { r: RationResult }) {
  if (r.status === "infeasible") {
    return (
      <Card>
        <h3 className="mb-1 font-display text-lg text-forest">No ration can meet these requirements</h3>
        <p className="text-sm text-ink">{r.message}</p>
        {r.best_achievable && Object.keys(r.best_achievable).length > 0 && (
          <ul className="mt-2 list-disc pl-5 text-sm text-muted">
            {r.best_achievable.cp_pct_dm !== undefined && <li>Best protein these feeds can reach: {r.best_achievable.cp_pct_dm}% of dry matter (needed {r.required?.cp_pct_dm}%).</li>}
            {r.best_achievable.me_mj_per_kg_dm !== undefined && <li>Best energy these feeds can reach: {r.best_achievable.me_mj_per_kg_dm} MJ/kg DM (needed {r.required?.me_mj_per_kg_dm}).</li>}
          </ul>
        )}
        <p className="mt-2 text-xs text-muted">Add a feed that is richer in what is missing, or check the requirement with your nutritionist.</p>
        {(r.warnings ?? []).map((w, i) => <p key={i} className="mt-1 text-xs text-muted">{w}</p>)}
      </Card>
    );
  }
  return (
    <div className="space-y-4">
      <Card>
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <h3 className="font-display text-lg text-forest">{r.profile}</h3>
          <Pill tone={r.confidence === "high" ? "good" : "warn"}>{r.confidence === "high" ? "Lab-verified values" : "Uses typical values: low confidence"}</Pill>
          {r.profile_status === "draft" && <Pill tone="warn">Draft profile: preview only</Pill>}
        </div>
        <div className="mb-4 grid grid-cols-2 gap-4 md:grid-cols-4">
          <div><p className="text-xs text-muted">Cost per head per day</p><p className="font-display text-xl text-forest">KES {money(r.cost_per_head_day)}</p></div>
          {r.cost_per_kg_gain != null && <div><p className="text-xs text-muted">Cost per kg of gain</p><p className="font-display text-xl text-forest">KES {money(r.cost_per_kg_gain)}</p></div>}
          {r.cost_per_litre_milk != null && <div><p className="text-xs text-muted">Cost per litre of milk</p><p className="font-display text-xl text-forest">KES {money(r.cost_per_litre_milk)}</p></div>}
          {(r.head ?? 1) > 1 && <div><p className="text-xs text-muted">Whole group per day ({r.head} head)</p><p className="font-display text-xl text-forest">KES {money(r.group_cost_per_day)}</p></div>}
        </div>
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-hairline text-left text-xs uppercase tracking-wider text-muted">
              <th className={th}>Feed</th><th className={clsx(th, "text-right")}>kg per head per day</th>{(r.head ?? 1) > 1 && <th className={clsx(th, "text-right")}>Group kg per day</th>}
              <th className={clsx(th, "text-right")}>% of dry matter</th><th className={clsx(th, "text-right")}>KES per head per day</th>
            </tr>
          </thead>
          <tbody>
            {r.feeds.map((f) => (
              <tr key={f.feed_id} className="border-b border-hairline/60">
                <td className="py-2">{f.name}{f.verified === false && <span className="ml-2 text-xs text-muted">(typical values)</span>}</td>
                <td className={clsx("py-2", right)}>{f.as_fed_kg.toFixed(2)}</td>
                {(r.head ?? 1) > 1 && <td className={clsx("py-2", right)}>{f.group_as_fed_kg?.toFixed(1)}</td>}
                <td className={clsx("py-2", right)}>{f.pct_of_dm?.toFixed(1)}</td><td className={clsx("py-2", right)}>{money(f.cost_per_head_day)}</td>
              </tr>
            ))}
            <tr className="font-medium"><td className="py-2">Total (as fed)</td><td className={clsx("py-2", right)}>{r.as_fed_total_kg?.toFixed(2)}</td>{(r.head ?? 1) > 1 && <td className={clsx("py-2", right)}>{r.group_as_fed_kg?.toFixed(1)}</td>}<td /><td className={clsx("py-2", right)}>{money(r.cost_per_head_day)}</td></tr>
          </tbody>
        </table>
        {r.stock_limited && <p className="mt-2 text-xs text-muted">Limited to what is in stock for feeds linked to a stock item.</p>}
      </Card>
      <Card>
        <h3 className="mb-2 font-display text-lg text-forest">Does it meet the requirements?</h3>
        <table className="w-full text-sm">
          <tbody>
            {r.checks.map((c) => (
              <tr key={c.key} className="border-b border-hairline/60">
                <td className="py-1.5">{c.label}</td>
                <td className="py-1.5 text-muted">{c.kind === "min" ? "at least" : "at most"} {c.required} {c.unit}</td>
                <td className={clsx("py-1.5", right)}>{c.achieved ?? "n/a"}</td>
                <td className={clsx("py-1.5 text-right", c.met ? "text-moss" : "text-clay")}>{c.met ? "Met" : "Not met"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {(r.warnings ?? []).map((w, i) => <p key={i} className="mt-2 text-xs text-muted">{w}</p>)}
      </Card>
      {r.ai_explanation && (
        <Card>
          <div className="mb-2 flex items-center gap-2"><h3 className="font-display text-lg text-forest">In plain words</h3><Pill tone="good">AI explanation of the result</Pill></div>
          <p className="text-sm">{r.ai_explanation.summary}</p>
          <p className="mt-2 text-sm text-muted">{r.ai_explanation.why_this_mix}</p>
          {r.ai_explanation.feeding_tips.length > 0 && <ul className="mt-2 list-disc pl-5 text-sm">{r.ai_explanation.feeding_tips.map((t, i) => <li key={i}>{t}</li>)}</ul>}
          {r.ai_explanation.watch_outs.length > 0 && <p className="mt-2 text-sm text-clay">Watch out: {r.ai_explanation.watch_outs.join("; ")}</p>}
          {r.ai_explanation.questions_for_nutritionist.length > 0 && <p className="mt-2 text-xs text-muted">To confirm with a nutritionist: {r.ai_explanation.questions_for_nutritionist.join("; ")}</p>}
        </Card>
      )}
      {r.ai_note && <p className="text-xs text-muted">{r.ai_note}</p>}
      <p className="text-xs text-muted">This is a suggestion worked out from your feed library, not a prescription. Change animals onto a new ration gradually, and have a nutritionist confirm the requirements.</p>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------- the panel
export function RationsPanel() {
  const status = useAdvisorStatus();
  const { feeds, profiles } = useLibrary();
  const [profileId, setProfileId] = useState("");
  const [weight, setWeight] = useState("");
  const [head, setHead] = useState("1");
  const [useStock, setUseStock] = useState(true);
  const [explain, setExplain] = useState(false);
  const [result, setResult] = useState<RationResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const selected = profiles.data?.find((p) => p.id === profileId);
  const run = useMutation({
    mutationFn: () => apiFetch<RationResult>("/api/v1/advisor/rations/optimise", {
      method: "POST",
      body: JSON.stringify({ profile_id: profileId, body_weight_kg: Number(weight), head: Number(head) || 1, use_stock: useStock, explain, allow_draft: selected?.status === "draft" }),
    }),
    onSuccess: (r) => { setResult(r); setError(null); },
    onError: (e) => { setResult(null); setError(errMsg(e, "Could not work out a ration.")); },
  });

  const [rows, setRows] = useState<{ feed_id: string; kg: string }[]>([{ feed_id: "", kg: "" }]);
  const [check, setCheck] = useState<RationResult | null>(null);
  const [checkError, setCheckError] = useState<string | null>(null);
  const evaluate = useMutation({
    mutationFn: () => apiFetch<RationResult>("/api/v1/advisor/rations/evaluate", {
      method: "POST",
      body: JSON.stringify({ profile_id: profileId, body_weight_kg: Number(weight), items: rows.filter((r) => r.feed_id && r.kg).map((r) => ({ feed_id: r.feed_id, as_fed_kg: Number(r.kg) })) }),
    }),
    onSuccess: (r) => { setCheck(r); setCheckError(null); },
    onError: (e) => { setCheck(null); setCheckError(errMsg(e, "Could not check that ration.")); },
  });

  if (profiles.data && feeds.data && (profiles.data.length === 0 || feeds.data.length === 0)) {
    return <EmptyState title="Set up your feed library first" body="Add the feeds you use (with what is in them and what they cost) and a ration profile for each group of animals, under Feeds and profiles. The starter templates there give you something to begin from." />;
  }
  const ready = profileId && Number(weight) >= 20;
  return (
    <div className="space-y-5">
      <Card>
        <h2 className="font-display text-lg text-forest">Find the cheapest ration</h2>
        <p className="mb-3 text-xs text-muted">Worked out by calculation from your feed library and stock, not guessed by the AI. It meets every requirement in the profile at the lowest cost.</p>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
          <Select id="rp-profile" label="Animal group (profile)" value={profileId} onChange={(e) => setProfileId(e.target.value)}>
            <option value="">Choose…</option>
            {(profiles.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}{p.status === "draft" ? " (draft)" : ""}</option>)}
          </Select>
          <Input id="rp-weight" label="Body weight (kg)" type="number" min="20" max="1200" value={weight} onChange={(e) => setWeight(e.target.value)} />
          <Input id="rp-head" label="Number of animals" type="number" min="1" value={head} onChange={(e) => setHead(e.target.value)} />
          <div className="flex flex-col justify-end gap-1 pb-1 text-sm">
            <label className="flex items-center gap-2"><input type="checkbox" checked={useStock} onChange={(e) => setUseStock(e.target.checked)} /> Limit to what is in stock</label>
            <Can permission="advisor.run">
              <label className={clsx("flex items-center gap-2", !status.data?.can_use_ai && "text-muted")}>
                <input type="checkbox" disabled={!status.data?.can_use_ai} checked={explain} onChange={(e) => setExplain(e.target.checked)} /> Explain it with AI
              </label>
            </Can>
          </div>
        </div>
        {selected?.status === "draft" && <p className="mt-2 text-xs text-clay">This profile has not been approved. The result is a preview only; approve the profile under Feeds and profiles once its requirements are confirmed.</p>}
        <div className="mt-3"><Button disabled={!ready || run.isPending} onClick={() => run.mutate()}>{run.isPending ? "Working…" : "Find the cheapest ration"}</Button></div>
      </Card>
      {error && <ErrorState message={error} />}
      {result && <RationResultView r={result} />}

      <Card>
        <h2 className="font-display text-lg text-forest">Check the ration you feed now</h2>
        <p className="mb-3 text-xs text-muted">Enter what one animal gets per day (as fed) and see whether it meets the profile chosen above, and what it costs.</p>
        <div className="space-y-2">
          {rows.map((row, i) => (
            <div key={i} className="grid grid-cols-[1fr_8rem_auto] items-end gap-2">
              <Select id={`ev-feed-${i}`} label={i === 0 ? "Feed" : ""} value={row.feed_id} onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, feed_id: e.target.value } : x)))}>
                <option value="">Choose…</option>{(feeds.data ?? []).map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
              </Select>
              <Input id={`ev-kg-${i}`} label={i === 0 ? "kg per day" : ""} type="number" min="0" step="0.1" value={row.kg} onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, kg: e.target.value } : x)))} />
              <Button variant="ghost" onClick={() => setRows(rows.length > 1 ? rows.filter((_, j) => j !== i) : [{ feed_id: "", kg: "" }])}>Remove</Button>
            </div>
          ))}
        </div>
        <div className="mt-3 flex gap-2">
          <Button variant="ghost" onClick={() => setRows([...rows, { feed_id: "", kg: "" }])}>Add a feed</Button>
          <Button disabled={!ready || !rows.some((r) => r.feed_id && r.kg) || evaluate.isPending} onClick={() => evaluate.mutate()}>{evaluate.isPending ? "Checking…" : "Check this ration"}</Button>
        </div>
        {checkError && <div className="mt-3"><ErrorState message={checkError} /></div>}
        {check && (
          <div className="mt-4">
            <p className="mb-2 text-sm">{check.all_met ? <span className="text-moss">This ration meets every requirement.</span> : <span className="text-clay">This ration falls short on some requirements.</span>} It costs KES {money(check.cost_per_head_day)} per head per day.</p>
            <table className="w-full text-sm"><tbody>
              {check.checks.map((c) => (
                <tr key={c.key} className="border-b border-hairline/60"><td className="py-1.5">{c.label}</td><td className="py-1.5 text-muted">{c.kind === "min" ? "at least" : "at most"} {c.required} {c.unit}</td>
                  <td className={clsx("py-1.5", right)}>{c.achieved ?? "n/a"}</td><td className={clsx("py-1.5 text-right", c.met ? "text-moss" : "text-clay")}>{c.met ? "Met" : "Not met"}</td></tr>
              ))}
            </tbody></table>
          </div>
        )}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------------------ library management
type FieldDef = { key: string; label: string; required?: boolean; step?: string };
const FEED_FIELDS: FieldDef[] = [
  { key: "dm_pct", label: "Dry matter (% of as-fed)", required: true }, { key: "cp_pct_dm", label: "Crude protein (% of DM)", required: true },
  { key: "me_mj_per_kg_dm", label: "Energy, ME (MJ/kg DM)", required: true }, { key: "ndf_pct_dm", label: "Fibre, NDF (% of DM)" },
  { key: "ca_pct_dm", label: "Calcium (% of DM)", step: "0.001" }, { key: "p_pct_dm", label: "Phosphorus (% of DM)", step: "0.001" },
  { key: "price_per_kg", label: "Price per kg as fed (KES)" }, { key: "max_inclusion_pct_dm", label: "Most allowed (% of DM)" }, { key: "min_inclusion_pct_dm", label: "Least required (% of DM)" },
];
const PROFILE_FIELDS: FieldDef[] = [
  { key: "dmi_pct_bw", label: "Dry matter intake (% of body weight)", required: true }, { key: "me_mj_per_kg_dm_min", label: "Energy needed (MJ/kg DM)", required: true },
  { key: "cp_pct_dm_min", label: "Protein needed (% of DM)", required: true }, { key: "ndf_pct_dm_min", label: "Fibre at least (% of DM)" },
  { key: "ca_pct_dm_min", label: "Calcium at least (% of DM)", step: "0.001" }, { key: "p_pct_dm_min", label: "Phosphorus at least (% of DM)", step: "0.001" },
  { key: "ca_p_ratio_min", label: "Ca:P ratio at least" }, { key: "ca_p_ratio_max", label: "Ca:P ratio at most" },
  { key: "min_forage_pct_dm", label: "Forage at least (% of DM)" }, { key: "max_concentrate_pct_dm", label: "Concentrate at most (% of DM)" },
  { key: "target_adg_kg", label: "Planned gain (kg/day)" }, { key: "target_milk_l", label: "Planned milk (L/day)" },
  { key: "body_weight_min_kg", label: "Body weight from (kg)" }, { key: "body_weight_max_kg", label: "Body weight to (kg)" },
];
const toState = (obj: Record<string, unknown> | null, fields: FieldDef[]) => Object.fromEntries(fields.map((f) => [f.key, obj && obj[f.key] != null ? String(obj[f.key]) : ""]));
const toBody = (state: Record<string, string>, fields: FieldDef[]) => Object.fromEntries(fields.map((f) => [f.key, state[f.key] === "" ? (f.required ? 0 : null) : Number(state[f.key])]));

function FeedModal({ feed, open, onClose }: { feed: Feed | null; open: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const items = useQuery<{ id: string; name: string; unit: string }[]>({ queryKey: ["advisor-stock-items"], queryFn: () => apiFetch("/api/v1/inventory/items"), enabled: open });
  const [name, setName] = useState(feed?.name ?? "");
  const [kind, setKind] = useState<string>(feed?.kind ?? "concentrate");
  const [nums, setNums] = useState<Record<string, string>>(toState(feed as unknown as Record<string, unknown> | null, FEED_FIELDS));
  const [item, setItem] = useState(feed?.inventory_item_id ?? "");
  const [source, setSource] = useState(feed?.source ?? "");
  const [verified, setVerified] = useState(feed?.verified ?? false);
  const [active, setActive] = useState(feed?.is_active ?? true);
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () => {
      const body = { name, kind, ...toBody(nums, FEED_FIELDS), inventory_item_id: item || null, source: source || null, verified, is_active: active };
      return feed ? apiFetch(`/api/v1/advisor/feeds/${feed.id}`, { method: "PATCH", body: JSON.stringify(body) })
                  : apiFetch("/api/v1/advisor/feeds", { method: "POST", body: JSON.stringify(body) });
    },
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["advisor-feeds"] }); setError(null); onClose(); },
    onError: (e) => setError(errMsg(e, "Could not save the feed.")),
  });
  return (
    <Modal open={open} onClose={onClose} title={feed ? `Edit ${feed.name}` : "Add a feed"}>
      <div className="space-y-3 text-sm">
        {error && <ErrorState message={error} />}
        <div className="grid grid-cols-2 gap-3">
          <Input id="fd-name" label="Name" value={name} onChange={(e) => setName(e.target.value)} />
          <Select id="fd-kind" label="Type" value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="forage">Forage (grass, hay, silage)</option><option value="concentrate">Concentrate (grain, meal)</option>
            <option value="by_product">By-product (bran, cake, molasses)</option><option value="mineral">Mineral supplement</option><option value="other">Other</option>
          </Select>
          {FEED_FIELDS.map((f) => <Input key={f.key} id={`fd-${f.key}`} label={f.label} type="number" step={f.step ?? "0.1"} min="0" value={nums[f.key]} onChange={(e) => setNums({ ...nums, [f.key]: e.target.value })} />)}
        </div>
        <Select id="fd-item" label="Linked stock item (takes the price and stock from your inventory)" value={item} onChange={(e) => setItem(e.target.value)}>
          <option value="">Not linked</option>{(items.data ?? []).map((i) => <option key={i.id} value={i.id}>{i.name} ({i.unit})</option>)}
        </Select>
        <Input id="fd-source" label="Where the nutrient values come from" value={source} onChange={(e) => setSource(e.target.value)} />
        <label className="flex items-center gap-2"><input type="checkbox" checked={verified} onChange={(e) => setVerified(e.target.checked)} /> These values come from a lab test or a nutritionist</label>
        {feed && <label className="flex items-center gap-2"><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> Use this feed in rations</label>}
        <Button className="w-full" disabled={!name || save.isPending} onClick={() => save.mutate()}>{save.isPending ? "Saving…" : "Save feed"}</Button>
      </div>
    </Modal>
  );
}

function ProfileModal({ profile, open, onClose }: { profile: Profile | null; open: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const [name, setName] = useState(profile?.name ?? "");
  const [species, setSpecies] = useState(profile?.species ?? "cattle");
  const [description, setDescription] = useState(profile?.description ?? "");
  const [nums, setNums] = useState<Record<string, string>>(toState(profile as unknown as Record<string, unknown> | null, PROFILE_FIELDS));
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () => {
      const body = { name, species, description: description || null, ...toBody(nums, PROFILE_FIELDS) };
      return profile ? apiFetch(`/api/v1/advisor/ration-profiles/${profile.id}`, { method: "PUT", body: JSON.stringify(body) })
                     : apiFetch("/api/v1/advisor/ration-profiles", { method: "POST", body: JSON.stringify(body) });
    },
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["advisor-profiles"] }); setError(null); onClose(); },
    onError: (e) => setError(errMsg(e, "Could not save the profile.")),
  });
  return (
    <Modal open={open} onClose={onClose} title={profile ? `Edit ${profile.name}` : "Add a ration profile"}>
      <div className="space-y-3 text-sm">
        {error && <ErrorState message={error} />}
        {profile?.status === "approved" && <p className="rounded-md border border-brass/40 bg-brass/10 px-3 py-2 text-xs">Saving changes sends this profile back to draft. It must be approved again before rations use the new numbers.</p>}
        <div className="grid grid-cols-2 gap-3">
          <Input id="pf-name" label="Name" value={name} onChange={(e) => setName(e.target.value)} />
          <Input id="pf-species" label="Species" value={species} onChange={(e) => setSpecies(e.target.value)} />
          {PROFILE_FIELDS.map((f) => <Input key={f.key} id={`pf-${f.key}`} label={f.label} type="number" step={f.step ?? "0.1"} min="0" value={nums[f.key]} onChange={(e) => setNums({ ...nums, [f.key]: e.target.value })} />)}
        </div>
        <Input id="pf-desc" label="Notes" value={description} onChange={(e) => setDescription(e.target.value)} />
        <Button className="w-full" disabled={!name || save.isPending} onClick={() => save.mutate()}>{save.isPending ? "Saving…" : "Save profile"}</Button>
      </div>
    </Modal>
  );
}

export function LibraryPanel() {
  const qc = useQueryClient();
  const { feeds, profiles } = useLibrary();
  const [editFeed, setEditFeed] = useState<{ feed: Feed | null } | null>(null);
  const [editProfile, setEditProfile] = useState<{ profile: Profile | null } | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const templates = useMutation({
    mutationFn: () => apiFetch<{ feeds_added: number; profiles_added: number }>("/api/v1/advisor/templates", { method: "POST" }),
    onSuccess: (r) => { setMessage(`Added ${r.feeds_added} feeds and ${r.profiles_added} profiles.`); qc.invalidateQueries({ queryKey: ["advisor-feeds"] }); qc.invalidateQueries({ queryKey: ["advisor-profiles"] }); },
    onError: (e) => setError(errMsg(e, "Could not load the templates.")),
  });
  const approve = useMutation({
    mutationFn: (id: string) => apiFetch(`/api/v1/advisor/ration-profiles/${id}/approve`, { method: "POST" }),
    onSuccess: () => { setError(null); qc.invalidateQueries({ queryKey: ["advisor-profiles"] }); },
    onError: (e) => setError(errMsg(e, "Could not approve the profile.")),
  });
  return (
    <div className="space-y-5">
      <Can permission="advisor.manage">
        <Card>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="max-w-2xl text-sm text-muted">New here? Load typical starter feeds and profiles. They use <strong>typical values, not lab results</strong>, and carry no prices: add your own prices and replace the values with your lab results or a nutritionist&apos;s targets before relying on them.</p>
            <Button variant="ghost" disabled={templates.isPending} onClick={() => templates.mutate()}>Load starter templates</Button>
          </div>
          {message && <p className="mt-2 text-sm text-moss">{message}</p>}
        </Card>
      </Can>
      {error && <ErrorState message={error} />}

      <Card>
        <div className="mb-3 flex items-center justify-between"><h2 className="font-display text-lg text-forest">Feeds</h2>
          <Can permission="advisor.manage"><Button onClick={() => setEditFeed({ feed: null })}>+ Add feed</Button></Can></div>
        {feeds.data && feeds.data.length === 0 ? <EmptyState title="No feeds yet" body="Add the feeds you use, with what is in them and what they cost." /> : (
          <div className="overflow-x-auto"><table className="w-full text-sm">
            <thead><tr className="border-b border-hairline text-left text-xs uppercase tracking-wider text-muted">
              <th className={th}>Feed</th><th className={th}>Type</th><th className={clsx(th, "text-right")}>DM %</th><th className={clsx(th, "text-right")}>CP %</th>
              <th className={clsx(th, "text-right")}>ME</th><th className={clsx(th, "text-right")}>KES/kg</th><th className={th}>Values</th><th />
            </tr></thead>
            <tbody>
              {(feeds.data ?? []).map((f) => (
                <tr key={f.id} className={clsx("border-b border-hairline/60", !f.is_active && "opacity-50")}>
                  <td className="py-2">{f.name}{f.inventory_item_id && <span className="ml-2 text-xs text-muted">linked to stock</span>}</td>
                  <td className="py-2 text-muted">{f.kind.replace("_", " ")}</td>
                  <td className={clsx("py-2", right)}>{f.dm_pct}</td><td className={clsx("py-2", right)}>{f.cp_pct_dm}</td><td className={clsx("py-2", right)}>{f.me_mj_per_kg_dm}</td>
                  <td className={clsx("py-2", right)}>{f.price_per_kg != null ? money(f.price_per_kg) : f.inventory_item_id ? "from stock" : <span className="text-clay">no price</span>}</td>
                  <td className="py-2">{f.verified ? <Pill tone="good">Verified</Pill> : <Pill tone="warn">Typical</Pill>}</td>
                  <td className="py-2 text-right"><Can permission="advisor.manage"><button className="text-xs font-medium text-forest underline" onClick={() => setEditFeed({ feed: f })}>Edit</button></Can></td>
                </tr>
              ))}
            </tbody>
          </table></div>
        )}
      </Card>

      <Card>
        <div className="mb-3 flex items-center justify-between"><h2 className="font-display text-lg text-forest">Ration profiles</h2>
          <Can permission="advisor.manage"><Button onClick={() => setEditProfile({ profile: null })}>+ Add profile</Button></Can></div>
        <p className="mb-3 text-xs text-muted">A profile says what a group of animals needs. Rations are only worked out from an <strong>approved</strong> profile: approve it once its numbers have been checked, ideally with a nutritionist.</p>
        {profiles.data && profiles.data.length === 0 ? <EmptyState title="No profiles yet" body="Add one for each group of animals you feed differently." /> : (
          <div className="space-y-2">
            {(profiles.data ?? []).map((p) => (
              <div key={p.id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-hairline px-3 py-2 text-sm">
                <div>
                  <span className="font-medium">{p.name}</span> <Pill tone={p.status === "approved" ? "good" : "warn"}>{p.status === "approved" ? "Approved" : "Draft"}</Pill>
                  <span className="block text-xs text-muted">{p.dmi_pct_bw}% of body weight as dry matter · energy ≥ {p.me_mj_per_kg_dm_min} MJ/kg · protein ≥ {p.cp_pct_dm_min}%{p.target_adg_kg ? ` · ${p.target_adg_kg} kg/day gain` : ""}{p.target_milk_l ? ` · ${p.target_milk_l} L/day` : ""}</span>
                </div>
                <Can permission="advisor.manage">
                  <div className="flex gap-2">
                    <Button variant="ghost" onClick={() => setEditProfile({ profile: p })}>Edit</Button>
                    {p.status !== "approved" && <Button disabled={approve.isPending} onClick={() => approve.mutate(p.id)}>Approve</Button>}
                  </div>
                </Can>
              </div>
            ))}
          </div>
        )}
      </Card>
      {editFeed && <FeedModal key={editFeed.feed?.id ?? "new"} feed={editFeed.feed} open onClose={() => setEditFeed(null)} />}
      {editProfile && <ProfileModal key={editProfile.profile?.id ?? "new"} profile={editProfile.profile} open onClose={() => setEditProfile(null)} />}
    </div>
  );
}
