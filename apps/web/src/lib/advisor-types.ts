// Types for the Advisor endpoints (api: /api/v1/advisor/...). Numbers arrive as JSON numbers; money is KES.

import type { ChatMessage } from "./chat-format";
export type { ChatMessage };
/** One page of the running chat, oldest first; `has_more` means earlier messages exist (ask again with before=<first seq>). */
export interface ChatPage { messages: ChatMessage[]; has_more: boolean }
export interface ChatSendResponse { user: ChatMessage; assistant: ChatMessage }

export interface AdvisorStatus {
  provider: string; model: string; provider_configured: boolean; org_enabled: boolean; can_use_ai: boolean; unavailable_reason: string | null;
  usage: { requests_today: number; tokens_month: number; daily_request_cap: number; monthly_token_cap: number };
}

export type Severity = "high" | "medium" | "low" | "info";
export interface Finding {
  id: string; kind: string; area: string; severity: Severity; title: string; detail: string;
  subject_type: string; subject_id: string | null; subject_label: string; evidence: Record<string, unknown>; actions: string[];
}
export interface InsightsResponse { count: number; by_severity: Record<Severity, number>; areas: string[]; findings: Finding[] }

export interface BriefingPriority { title: string; why: string; action: string; finding_ids: string[] }
export interface Briefing { headline: string; priorities: BriefingPriority[]; watch: string[]; good_news: string[] }
export interface BriefingResponse { source: "ai" | "rules"; briefing: Briefing; findings_count: number; ai_note: string | null; recommendation_id?: string }

export interface Explanation {
  summary: string; likely_causes: { cause: string; evidence: string; confidence: string }[];
  actions: { action: string; why: string; when: string }[]; vet_needed: boolean; missing_data: string[];
}
export interface ExplainResponse { recommendation_id: string; finding: Finding; explanation: Explanation; tools_used: string[] }
export interface DraftResponse { recommendation_id: string; draft: { subject: string | null; body: string }; note: string }
export interface AskResponse { recommendation_id: string; answer: string; tools_used: string[] }

export type FeedKind = "forage" | "concentrate" | "by_product" | "mineral" | "other";
export interface Feed {
  id: string; name: string; kind: FeedKind; dm_pct: number; cp_pct_dm: number; me_mj_per_kg_dm: number; ndf_pct_dm: number | null;
  ca_pct_dm: number | null; p_pct_dm: number | null; price_per_kg: number | null; max_inclusion_pct_dm: number | null;
  min_inclusion_pct_dm: number | null; inventory_item_id: string | null; source: string | null; verified: boolean; is_active: boolean;
}
export interface Profile {
  id: string; name: string; species: string; description: string | null; body_weight_min_kg: number | null; body_weight_max_kg: number | null;
  target_adg_kg: number | null; target_milk_l: number | null; dmi_pct_bw: number; me_mj_per_kg_dm_min: number; cp_pct_dm_min: number;
  ndf_pct_dm_min: number | null; ca_pct_dm_min: number | null; p_pct_dm_min: number | null; ca_p_ratio_min: number | null; ca_p_ratio_max: number | null;
  min_forage_pct_dm: number | null; max_concentrate_pct_dm: number | null; status: "draft" | "approved"; is_template: boolean;
}

export interface RationCheck { key: string; label: string; required: number; achieved: number | null; kind: "min" | "max"; unit: string; met: boolean }
export interface RationFeedRow { feed_id: string; name: string; kind: string; as_fed_kg: number; dm_kg: number; pct_of_dm?: number; cost_per_head_day?: number; verified?: boolean; group_as_fed_kg?: number }
export interface RationNarrative {
  summary: string; why_this_mix: string; feeding_tips: string[]; watch_outs: string[]; questions_for_nutritionist: string[];
}
export interface RationResult {
  status?: "optimal" | "infeasible"; profile: string; profile_status?: string; body_weight_kg?: number; head?: number; dmi_kg?: number;
  feeds: RationFeedRow[]; as_fed_total_kg?: number; cost_per_head_day: number; cost_per_kg_gain: number | null; cost_per_litre_milk: number | null;
  group_cost_per_day?: number; group_as_fed_kg?: number; checks: RationCheck[]; all_met: boolean; warnings?: string[]; binding?: string[];
  confidence?: "high" | "low"; stock_limited?: boolean; recommendation_id?: string; ai_explanation?: RationNarrative; ai_note?: string;
  // infeasible
  blockers?: string[]; best_achievable?: Record<string, number>; required?: Record<string, number>; message?: string;
}

export interface Recommendation {
  id: string; kind: string; source: "ai" | "rules"; title: string; summary: string | null; payload: Record<string, unknown>;
  status: "proposed" | "accepted" | "dismissed"; rating: number | null; review_note: string | null; created_at: string; reviewed_at: string | null; model: string | null;
}
