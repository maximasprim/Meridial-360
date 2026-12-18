"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { Can } from "@/components/can";
import { Card, Button, Select, Input, ErrorState, EmptyState } from "@/components/ui";
import { AiNotice, Pill, errMsg, useAdvisorStatus } from "@/components/advisor-common";
import { apiFetch } from "@/lib/api";
import { formatDate } from "@/lib/format";
import type { AskResponse, Recommendation } from "@/lib/advisor-types";

// ----------------------------------------------------------------------------------------------------- ask
const SUGGESTIONS = ["Which animals are furthest behind target, and by how much?", "Will my feed last the week?", "How did my milk production change over the last two weeks?",
  "What are my biggest expenses this month?", "Who owes me the most money?"];

export function AskPanel() {
  const status = useAdvisorStatus();
  const [messages, setMessages] = useState<{ role: "user" | "assistant"; text: string; tools?: string[] }[]>([]);
  const [question, setQuestion] = useState("");
  const [error, setError] = useState<string | null>(null);
  const ask = useMutation({
    mutationFn: (q: string) => apiFetch<AskResponse>("/api/v1/advisor/ask", {
      method: "POST", body: JSON.stringify({ question: q, history: messages.slice(-10).map((m) => ({ role: m.role, text: m.text })) }),
    }),
    onSuccess: (r) => { setMessages((m) => [...m, { role: "assistant", text: r.answer, tools: r.tools_used }]); setError(null); },
    onError: (e) => setError(errMsg(e, "The assistant could not answer right now.")),
  });
  const send = (q: string) => {
    if (!q.trim() || ask.isPending) return;
    setMessages((m) => [...m, { role: "user", text: q.trim() }]);
    setQuestion("");
    ask.mutate(q.trim());
  };
  const off = !status.data?.can_use_ai;
  return (
    <div className="space-y-4">
      <AiNotice status={status.data} />
      <Card>
        <p className="mb-3 text-xs text-muted">Ask about your farm in plain words. The assistant looks at your records, only the parts you are allowed to see. It gives advice to consider, does not diagnose illness, and changes nothing.</p>
        <div className="mb-3 max-h-[28rem] space-y-3 overflow-y-auto">
          {messages.length === 0 && (
            <div className="flex flex-wrap gap-2">{SUGGESTIONS.map((s) => (
              <button key={s} disabled={off} onClick={() => send(s)} className="rounded-full border border-hairline px-3 py-1 text-xs text-muted hover:text-ink disabled:opacity-50">{s}</button>
            ))}</div>
          )}
          {messages.map((m, i) => (
            <div key={i} className={clsx("rounded-md px-3 py-2 text-sm", m.role === "user" ? "ml-10 bg-forest/10" : "mr-10 border border-hairline bg-white/60")}>
              <p className="whitespace-pre-wrap">{m.text}</p>
              {m.tools && m.tools.length > 0 && <p className="mt-1 text-xs text-muted">Looked at: {[...new Set(m.tools)].map((t) => t.replace(/_/g, " ").replace(/^get /, "")).join(", ")}</p>}
            </div>
          ))}
          {ask.isPending && <p className="text-sm text-muted">Looking at your records…</p>}
        </div>
        {error && <div className="mb-3"><ErrorState message={error} /></div>}
        <Can permission="advisor.run">
          <form onSubmit={(e) => { e.preventDefault(); send(question); }} className="flex gap-2">
            <input className="flex-1 rounded-md border border-hairline bg-paper px-3 py-2 text-sm" placeholder="Ask a question about your farm…" maxLength={1000} value={question} disabled={off}
              onChange={(e) => setQuestion(e.target.value)} aria-label="Your question" />
            <Button type="submit" disabled={off || ask.isPending || question.trim().length < 2}>Ask</Button>
          </form>
        </Can>
      </Card>
    </div>
  );
}

// --------------------------------------------------------------------------------------------------- history
function PayloadView({ rec }: { rec: Recommendation }) {
  const p = rec.payload as Record<string, unknown>;
  const list = (v: unknown) => (Array.isArray(v) ? (v as unknown[]) : []);
  if (rec.kind === "briefing") {
    return <ol className="list-decimal space-y-1 pl-5 text-sm">{list(p.priorities).map((x, i) => { const o = x as { title: string; action: string }; return <li key={i}>{o.title}: <span className="text-muted">{o.action}</span></li>; })}</ol>;
  }
  if (rec.kind === "explain") {
    return (
      <div className="space-y-1 text-sm"><p>{String(p.summary ?? "")}</p>
        <ul className="list-disc pl-5">{list(p.actions).map((x, i) => { const o = x as { action: string; when: string }; return <li key={i}>{o.action} <span className="text-muted">({o.when})</span></li>; })}</ul></div>
    );
  }
  if (rec.kind === "ask") return <p className="whitespace-pre-wrap text-sm">{String(p.answer ?? "")}</p>;
  if (rec.kind === "draft") return <p className="whitespace-pre-wrap text-sm">{String((p as { body?: string }).body ?? "")}</p>;
  if (rec.kind === "ration") {
    const feeds = list(p.feeds) as { name: string; as_fed_kg: number }[];
    return <p className="text-sm">{p.status === "optimal" ? feeds.map((f) => `${f.name} ${f.as_fed_kg.toFixed(2)} kg`).join(" · ") : String(p.message ?? "")}</p>;
  }
  return null;
}

function HistoryItem({ rec }: { rec: Recommendation }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [rating, setRating] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const review = useMutation({
    mutationFn: (status: "accepted" | "dismissed") => apiFetch(`/api/v1/advisor/recommendations/${rec.id}/review`, { method: "POST", body: JSON.stringify({ status, rating: rating ? Number(rating) : null, note: note || null }) }),
    onSuccess: () => { setError(null); qc.invalidateQueries({ queryKey: ["advisor-history"] }); },
    onError: (e) => setError(errMsg(e, "Could not save your decision.")),
  });
  return (
    <Card>
      <button className="flex w-full items-start justify-between gap-3 text-left" onClick={() => setOpen(!open)} aria-expanded={open}>
        <div>
          <div className="mb-1 flex flex-wrap items-center gap-2">
            <Pill>{rec.kind}</Pill><Pill tone={rec.source === "ai" ? "good" : "muted"}>{rec.source === "ai" ? "AI" : "Calculated"}</Pill>
            <Pill tone={rec.status === "accepted" ? "good" : rec.status === "dismissed" ? "warn" : "muted"}>{rec.status}</Pill>
          </div>
          <p className="font-medium text-ink">{rec.title}</p>
          {rec.summary && <p className="text-sm text-muted">{rec.summary.slice(0, 160)}</p>}
        </div>
        <span className="whitespace-nowrap text-xs text-muted">{formatDate(rec.created_at.slice(0, 10))}</span>
      </button>
      {open && (
        <div className="mt-3 space-y-3 border-t border-hairline pt-3">
          <PayloadView rec={rec} />
          {rec.review_note && <p className="text-xs text-muted">Your note: {rec.review_note}{rec.rating ? ` · rated ${rec.rating}/5` : ""}</p>}
          {error && <ErrorState message={error} />}
          <Can permission="advisor.run">
            <div className="flex flex-wrap items-end gap-2">
              <Select id={`rate-${rec.id}`} label="How useful was it?" value={rating} onChange={(e) => setRating(e.target.value)}>
                <option value="">No rating</option>{[5, 4, 3, 2, 1].map((n) => <option key={n} value={n}>{n} of 5</option>)}
              </Select>
              <Input id={`note-${rec.id}`} label="Note (what you did)" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
              <Button disabled={review.isPending} onClick={() => review.mutate("accepted")}>I acted on this</Button>
              <Button variant="ghost" disabled={review.isPending} onClick={() => review.mutate("dismissed")}>Dismiss</Button>
            </div>
          </Can>
        </div>
      )}
    </Card>
  );
}

export function HistoryPanel() {
  const [kind, setKind] = useState("");
  const q = useQuery<Recommendation[]>({ queryKey: ["advisor-history", kind], queryFn: () => apiFetch<Recommendation[]>(`/api/v1/advisor/recommendations${kind ? `?kind=${kind}` : ""}`) });
  return (
    <div className="space-y-3">
      <p className="max-w-3xl text-xs text-muted">Everything the advisor has suggested for you, so you can record what you did about it. You see your own; a farm owner sees everyone&apos;s.</p>
      <Select id="hist-kind" label="Show" value={kind} onChange={(e) => setKind(e.target.value)}>
        <option value="">Everything</option><option value="briefing">Briefings</option><option value="explain">Explanations</option><option value="ration">Rations</option><option value="ask">Questions</option><option value="draft">Drafted messages</option>
      </Select>
      {q.error && <ErrorState message={errMsg(q.error, "Could not load the history.")} />}
      {q.data && q.data.length === 0 && <EmptyState title="Nothing yet" body="Suggestions appear here once you run a briefing, a ration or ask a question." />}
      {(q.data ?? []).map((r) => <HistoryItem key={r.id} rec={r} />)}
    </div>
  );
}

// -------------------------------------------------------------------------------------------------- settings
export function SettingsPanel() {
  const qc = useQueryClient();
  const status = useAdvisorStatus();
  const [error, setError] = useState<string | null>(null);
  const [test, setTest] = useState<string | null>(null);
  const toggle = useMutation({
    mutationFn: (on: boolean) => apiFetch("/api/v1/advisor/settings", { method: "PUT", body: JSON.stringify({ ai_enabled: on }) }),
    onSuccess: () => { setError(null); qc.invalidateQueries({ queryKey: ["advisor-status"] }); },
    onError: (e) => setError(errMsg(e, "Could not change the setting.")),
  });
  const check = useMutation({
    mutationFn: () => apiFetch<{ ok: boolean; model: string; reply: string }>("/api/v1/advisor/test", { method: "POST" }),
    onSuccess: (r) => { setTest(`Connected to ${r.model}. It replied: "${r.reply}".`); setError(null); },
    onError: (e) => { setTest(null); setError(errMsg(e, "The connection test failed.")); },
  });
  const s = status.data;
  const pct = (a: number, b: number) => Math.min(100, Math.round((a / Math.max(b, 1)) * 100));
  return (
    <div className="space-y-4">
      {error && <ErrorState message={error} />}
      {s && (
        <Card>
          <h2 className="mb-3 font-display text-lg text-forest">AI assistant</h2>
          <dl className="grid grid-cols-1 gap-2 text-sm md:grid-cols-2">
            <div className="flex justify-between border-b border-hairline/60 pb-1"><dt className="text-muted">Set up on the server</dt><dd>{s.provider_configured ? <Pill tone="good">Yes ({s.provider}, {s.model})</Pill> : <Pill tone="warn">No</Pill>}</dd></div>
            <div className="flex justify-between border-b border-hairline/60 pb-1"><dt className="text-muted">Switched on for this farm</dt><dd>{s.org_enabled ? <Pill tone="good">On</Pill> : <Pill>Off</Pill>}</dd></div>
            <div className="flex justify-between border-b border-hairline/60 pb-1"><dt className="text-muted">Requests today</dt><dd>{s.usage.requests_today} of {s.usage.daily_request_cap} ({pct(s.usage.requests_today, s.usage.daily_request_cap)}%)</dd></div>
            <div className="flex justify-between border-b border-hairline/60 pb-1"><dt className="text-muted">Usage this month</dt><dd>{s.usage.tokens_month.toLocaleString()} of {s.usage.monthly_token_cap.toLocaleString()} units ({pct(s.usage.tokens_month, s.usage.monthly_token_cap)}%)</dd></div>
          </dl>
          {!s.provider_configured && <p className="mt-3 text-sm text-muted">To set it up, put <code>AI_PROVIDER=gemini</code> and <code>GEMINI_API_KEY=…</code> in the server&apos;s <code>.env</code> and restart. Your administrator keeps the key; it is never shown here.</p>}
        </Card>
      )}
      <Card>
        <h2 className="mb-2 font-display text-lg text-forest">What the AI assistant can see</h2>
        <p className="text-sm text-muted">When it is on, questions and explanations send a summary of the records that answer them to Google&apos;s Gemini service: animal tag numbers, weights and growth, milk totals, stock and feed use, finance totals, and for payment reminders a customer&apos;s name and the amount owed. It never receives phone numbers or e-mail addresses, and each person&apos;s assistant can only reach the records that person may open. It cannot change anything. Insights and the ration optimiser never send anything and work with it switched off.</p>
        <Can permission="advisor.manage">
          <div className="mt-4 flex flex-wrap gap-2">
            {s?.org_enabled
              ? <Button variant="ghost" disabled={toggle.isPending} onClick={() => toggle.mutate(false)}>Switch AI assistant off</Button>
              : <Button disabled={toggle.isPending || !s?.provider_configured} onClick={() => toggle.mutate(true)}>I understand: switch AI assistant on</Button>}
            <Button variant="ghost" disabled={check.isPending || !s?.provider_configured} onClick={() => check.mutate()}>{check.isPending ? "Testing…" : "Test the connection"}</Button>
          </div>
          {test && <p className="mt-2 text-sm text-moss">{test}</p>}
          <p className="mt-2 text-xs text-muted">The connection test sends no farm data.</p>
        </Can>
      </Card>
    </div>
  );
}
