"use client";

import { useQuery } from "@tanstack/react-query";
import { clsx } from "clsx";
import { apiFetch, ApiError } from "@/lib/api";
import type { AdvisorStatus, Severity } from "@/lib/advisor-types";

export const errMsg = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

export function useAdvisorStatus(options?: { enabled?: boolean }) {
  return useQuery<AdvisorStatus>({ queryKey: ["advisor-status"], queryFn: () => apiFetch<AdvisorStatus>("/api/v1/advisor/status"), staleTime: 30_000, enabled: options?.enabled ?? true });
}

const SEVERITY_STYLE: Record<Severity, string> = {
  high: "bg-clay/15 text-clay", medium: "bg-brass/20 text-ink", low: "bg-hairline text-muted", info: "bg-moss/15 text-moss",
};
const SEVERITY_LABEL: Record<Severity, string> = { high: "Needs attention", medium: "Worth a look", low: "Minor", info: "Good news" };

export function SeverityBadge({ severity }: { severity: Severity }) {
  return <span className={clsx("rounded-full px-2.5 py-0.5 text-xs font-medium", SEVERITY_STYLE[severity])}>{SEVERITY_LABEL[severity]}</span>;
}

export function Pill({ children, tone = "muted" }: { children: React.ReactNode; tone?: "muted" | "good" | "warn" }) {
  return (
    <span className={clsx("rounded-full px-2 py-0.5 text-xs font-medium",
      tone === "good" ? "bg-moss/15 text-moss" : tone === "warn" ? "bg-brass/20 text-ink" : "bg-hairline text-muted")}>
      {children}
    </span>
  );
}

/** Says why the AI is not available (never an error: the rest of the Advisor works without it). */
export function AiNotice({ status }: { status: AdvisorStatus | undefined }) {
  if (!status || status.can_use_ai) return null;
  return (
    <p className="rounded-md border border-hairline bg-white/60 px-3 py-2 text-sm text-muted">
      <span className="font-medium text-ink">AI assistant is off.</span> {status.unavailable_reason} Insights and the ration optimiser still work.
    </p>
  );
}

/** A short "label: value" list for a finding's evidence. */
export function EvidenceList({ evidence }: { evidence: Record<string, unknown> }) {
  const simple = Object.entries(evidence).filter(([, v]) => ["string", "number", "boolean"].includes(typeof v) && v !== null);
  if (simple.length === 0) return null;
  return (
    <dl className="mt-2 grid grid-cols-2 gap-x-6 gap-y-1 text-xs md:grid-cols-3">
      {simple.map(([k, v]) => (
        <div key={k} className="flex justify-between gap-2 border-b border-hairline/60 pb-1">
          <dt className="text-muted">{k.replace(/_/g, " ")}</dt><dd className="font-medium text-ink">{String(v)}</dd>
        </div>
      ))}
    </dl>
  );
}
