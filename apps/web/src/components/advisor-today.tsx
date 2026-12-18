"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { Can } from "@/components/can";
import { Card, Button, Modal, ErrorState, EmptyState } from "@/components/ui";
import { AiNotice, EvidenceList, Pill, SeverityBadge, errMsg, useAdvisorStatus } from "@/components/advisor-common";
import { apiFetch } from "@/lib/api";
import type { BriefingResponse, DraftResponse, ExplainResponse, Finding, InsightsResponse } from "@/lib/advisor-types";

const AREA_LABEL: Record<string, string> = { weights: "Weights and growth", dairy: "Dairy", inventory: "Stock", finance: "Finance", receivables: "Customers owing" };

/** Accept / dismiss a stored suggestion (only records the decision). */
function ReviewBar({ id, onDone }: { id: string; onDone: () => void }) {
  const qc = useQueryClient();
  const review = useMutation({
    mutationFn: (status: "accepted" | "dismissed") => apiFetch(`/api/v1/advisor/recommendations/${id}/review`, { method: "POST", body: JSON.stringify({ status }) }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["advisor-history"] }); onDone(); },
  });
  return (
    <div className="flex items-center gap-2">
      <Button disabled={review.isPending} onClick={() => review.mutate("accepted")}>Useful, I will act on it</Button>
      <Button variant="ghost" disabled={review.isPending} onClick={() => review.mutate("dismissed")}>Not useful</Button>
    </div>
  );
}

function ExplainModal({ finding, onClose }: { finding: Finding | null; onClose: () => void }) {
  const [result, setResult] = useState<ExplainResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const explain = useMutation({
    mutationFn: (f: Finding) => apiFetch<ExplainResponse>("/api/v1/advisor/explain", { method: "POST", body: JSON.stringify({ finding_id: f.id }) }),
    onSuccess: (r) => { setResult(r); setError(null); },
    onError: (e) => setError(errMsg(e, "The assistant could not explain this right now.")),
  });
  const close = () => { setResult(null); setError(null); explain.reset(); onClose(); };
  if (!finding) return null;
  const x = result?.explanation;
  return (
    <Modal open={!!finding} onClose={close} title="Explain this with the AI assistant">
      <div className="space-y-3 text-sm">
        <p className="font-medium text-ink">{finding.title}</p>
        {error && <ErrorState message={error} />}
        {!result && !explain.isPending && <Button onClick={() => explain.mutate(finding)}>Explain what is going on</Button>}
        {explain.isPending && <p className="text-muted">The assistant is looking at your records… this can take a few seconds.</p>}
        {x && (
          <>
            <p>{x.summary}</p>
            {x.vet_needed && <p className="rounded-md border border-clay/30 bg-clay/5 px-3 py-2 text-clay">A health cause is possible: have a vet examine the animals. The assistant does not diagnose or advise treatment.</p>}
            {x.likely_causes.length > 0 && (
              <div>
                <h4 className="mb-1 text-xs font-medium uppercase tracking-wider text-muted">Likely causes</h4>
                <ul className="space-y-2">
                  {x.likely_causes.map((c, i) => (
                    <li key={i} className="rounded-md border border-hairline px-3 py-2">
                      <span className="font-medium">{c.cause}</span> <Pill tone={c.confidence === "high" ? "good" : "muted"}>{c.confidence} confidence</Pill>
                      <span className="block text-xs text-muted">{c.evidence}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {x.actions.length > 0 && (
              <div>
                <h4 className="mb-1 text-xs font-medium uppercase tracking-wider text-muted">What to do</h4>
                <ul className="space-y-2">
                  {x.actions.map((a, i) => (
                    <li key={i} className="rounded-md border border-hairline px-3 py-2"><span className="font-medium">{a.action}</span> <span className="text-muted">({a.when})</span>
                      <span className="block text-xs text-muted">{a.why}</span></li>
                  ))}
                </ul>
              </div>
            )}
            {x.missing_data.length > 0 && <p className="text-xs text-muted">Would help to record: {x.missing_data.join("; ")}.</p>}
            <ReviewBar id={result!.recommendation_id} onDone={close} />
          </>
        )}
      </div>
    </Modal>
  );
}

function DraftModal({ finding, onClose }: { finding: Finding | null; onClose: () => void }) {
  const [tone, setTone] = useState("friendly");
  const [text, setText] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const draft = useMutation({
    mutationFn: (f: Finding) => apiFetch<DraftResponse>("/api/v1/advisor/draft", { method: "POST", body: JSON.stringify({ kind: "receivable_reminder", subject_id: f.subject_id, tone }) }),
    onSuccess: (r) => { setText(r.draft.body); setNote(r.note); setError(null); },
    onError: (e) => setError(errMsg(e, "The assistant could not draft that right now.")),
  });
  const close = () => { setText(""); setNote(null); setError(null); draft.reset(); onClose(); };
  if (!finding) return null;
  return (
    <Modal open={!!finding} onClose={close} title="Draft a payment reminder">
      <div className="space-y-3 text-sm">
        <p className="text-muted">{finding.title}</p>
        {error && <ErrorState message={error} />}
        <label className="block text-xs text-muted">Tone
          <select className="ml-2 rounded border border-hairline bg-paper px-2 py-1 text-sm text-ink" value={tone} onChange={(e) => setTone(e.target.value)}>
            <option value="friendly">Friendly</option><option value="firm">Firm</option><option value="formal">Formal</option>
          </select>
        </label>
        <Button disabled={draft.isPending} onClick={() => draft.mutate(finding)}>{draft.isPending ? "Drafting…" : text ? "Draft again" : "Draft the message"}</Button>
        {text && (
          <>
            <textarea className="h-32 w-full rounded-md border border-hairline bg-paper p-2 text-sm" value={text} onChange={(e) => setText(e.target.value)} aria-label="Drafted message" />
            <p className="text-xs text-muted">{note} Add your payment details where it says [PAYMENT DETAILS].</p>
            <Button variant="ghost" onClick={() => navigator.clipboard?.writeText(text)}>Copy text</Button>
          </>
        )}
      </div>
    </Modal>
  );
}

function FindingCard({ f, aiOn, onExplain, onDraft }: { f: Finding; aiOn: boolean; onExplain: (f: Finding) => void; onDraft: (f: Finding) => void }) {
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="mb-1 flex items-center gap-2"><SeverityBadge severity={f.severity} /><span className="text-xs text-muted">{AREA_LABEL[f.area] ?? f.area}</span></div>
          <h3 className="font-medium text-ink">{f.title}</h3>
          <p className="text-sm text-muted">{f.detail}</p>
        </div>
        <Can permission="advisor.run">
          <div className="flex gap-2">
            {f.kind === "debt_overdue" && <Button variant="ghost" disabled={!aiOn} onClick={() => onDraft(f)}>Draft reminder</Button>}
            <Button variant="ghost" disabled={!aiOn} onClick={() => onExplain(f)} title={aiOn ? "" : "The AI assistant is off"}>Explain with AI</Button>
          </div>
        </Can>
      </div>
      <EvidenceList evidence={f.evidence} />
      {f.actions.length > 0 && (
        <ul className="mt-3 list-disc space-y-0.5 pl-5 text-sm text-ink">{f.actions.map((a, i) => <li key={i}>{a}</li>)}</ul>
      )}
    </Card>
  );
}

export function TodayPanel() {
  const status = useAdvisorStatus();
  const [area, setArea] = useState<string>("all");
  const [explaining, setExplaining] = useState<Finding | null>(null);
  const [drafting, setDrafting] = useState<Finding | null>(null);
  const insights = useQuery<InsightsResponse>({ queryKey: ["advisor-insights"], queryFn: () => apiFetch<InsightsResponse>("/api/v1/advisor/insights") });
  const [briefing, setBriefing] = useState<BriefingResponse | null>(null);
  const [briefError, setBriefError] = useState<string | null>(null);
  const brief = useMutation({
    mutationFn: (useAi: boolean) => apiFetch<BriefingResponse>("/api/v1/advisor/briefing", { method: "POST", body: JSON.stringify({ use_ai: useAi }) }),
    onSuccess: (r) => { setBriefing(r); setBriefError(null); },
    onError: (e) => setBriefError(errMsg(e, "Could not build the briefing.")),
  });
  const aiOn = !!status.data?.can_use_ai;
  const shown = (insights.data?.findings ?? []).filter((f) => area === "all" || f.area === area);
  return (
    <div className="space-y-5">
      <AiNotice status={status.data} />
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-display text-lg text-forest">Today&apos;s briefing</h2>
            <p className="text-xs text-muted">The most important things first, with one thing to do about each.</p>
          </div>
          <div className="flex gap-2">
            <Button variant="ghost" disabled={brief.isPending} onClick={() => brief.mutate(false)}>From my records</Button>
            <Can permission="advisor.run"><Button disabled={brief.isPending || !aiOn} onClick={() => brief.mutate(true)}>{brief.isPending ? "Working…" : "Write it with AI"}</Button></Can>
          </div>
        </div>
        {briefError && <div className="mt-3"><ErrorState message={briefError} /></div>}
        {briefing && (
          <div className="mt-4 space-y-3 text-sm">
            <div className="flex items-center gap-2"><p className="font-medium text-ink">{briefing.briefing.headline}</p><Pill tone={briefing.source === "ai" ? "good" : "muted"}>{briefing.source === "ai" ? "Written by AI" : "Built from your records"}</Pill></div>
            {briefing.ai_note && <p className="text-xs text-muted">{briefing.ai_note}</p>}
            <ol className="space-y-2">
              {briefing.briefing.priorities.map((p, i) => (
                <li key={i} className="rounded-md border border-hairline px-3 py-2"><span className="font-medium">{i + 1}. {p.title}</span>
                  <span className="block text-muted">{p.why}</span><span className="block text-forest">Do: {p.action}</span></li>
              ))}
            </ol>
            {briefing.briefing.watch.length > 0 && <p className="text-xs text-muted">Keep an eye on: {briefing.briefing.watch.join("; ")}.</p>}
            {briefing.briefing.good_news.length > 0 && <p className="text-xs text-moss">Good news: {briefing.briefing.good_news.join("; ")}.</p>}
            {briefing.recommendation_id && <ReviewBar id={briefing.recommendation_id} onDone={() => undefined} />}
          </div>
        )}
      </Card>

      <div>
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <h2 className="mr-2 font-display text-lg text-forest">What needs attention</h2>
          {["all", ...(insights.data?.areas ?? [])].map((a) => (
            <button key={a} onClick={() => setArea(a)} className={clsx("rounded-full border px-3 py-1 text-xs", area === a ? "border-forest bg-forest text-paper" : "border-hairline text-muted hover:text-ink")}>
              {a === "all" ? "All" : AREA_LABEL[a] ?? a}
            </button>
          ))}
        </div>
        {insights.error && <ErrorState message={errMsg(insights.error, "Could not load insights.")} />}
        {insights.data && shown.length === 0 && <EmptyState title="Nothing needs attention" body="No problems were found in the records you can see. Keep recording weights, milk and stock so this stays useful." />}
        <div className="space-y-3">{shown.map((f) => <FindingCard key={f.id} f={f} aiOn={aiOn} onExplain={setExplaining} onDraft={setDrafting} />)}</div>
      </div>
      <ExplainModal finding={explaining} onClose={() => setExplaining(null)} />
      <DraftModal finding={drafting} onClose={() => setDrafting(null)} />
    </div>
  );
}
