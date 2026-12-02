import { ApiError } from "@/lib/api";

export interface FarmOption { id: string; name: string }
export interface IntakeBatch {
  id: string; batch_number: number; name: string; delivered_on: string; farm_id: string | null; source: string | null; sex_class: string;
  head_purchased: number; landed_cost: number; landed_cost_per_head: number; head_registered: number; head_active: number;
  production_cycle_id?: string | null;
  target_days?: number | null; target_weight_kg?: string | number | null;   // market-ready weight for the batch (used by the Weights page)
}
export interface SaleBatch {
  id: string; batch_number: number; sold_on: string; price_per_kg: string | null; buyer_name: string | null;
  head_sold: number; total_weight_kg: number; total_amount: number;
}
export interface ActiveAnimal {
  animal_id: string; tag: string; intake_batch: number | null; latest_weight: number | null; status: string; days_on_farm: number;
}

export const kes = (n: number | null | undefined) => (n == null ? "-" : new Intl.NumberFormat("en-KE", { maximumFractionDigits: 0 }).format(n));
export const errMsg = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);
export const todayIso = () => new Date().toISOString().slice(0, 10);
export const FIELD = "w-full rounded border border-hairline bg-white px-2 py-1 text-sm focus:border-brass focus:outline-none";

export interface ParsedLine { tag: string; weight: number; price?: number }

/** "A01 349", "A02, 331.5" or "A03<TAB>342 330": a tag, then a weight (kg), then optionally a price per kg. */
export function parseTagLines(text: string, allowPrice = false): { rows: ParsedLine[]; bad: string[] } {
  const rows: ParsedLine[] = [];
  const bad: string[] = [];
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const parts = line.split(/[\s,;\t]+/).filter(Boolean);
    const nums = parts.slice(1).map(Number);
    const okNums = nums.length >= 1 && nums.length <= (allowPrice ? 2 : 1) && nums.every((n) => Number.isFinite(n) && n > 0);
    if (!okNums) { bad.push(line); continue; }
    rows.push({ tag: parts[0], weight: nums[0], price: allowPrice && nums.length === 2 ? nums[1] : undefined });
  }
  const seen = new Set<string>();
  const dup = rows.filter((r) => (seen.has(r.tag) ? true : (seen.add(r.tag), false))).map((r) => `${r.tag} (listed twice)`);
  return { rows, bad: [...bad, ...dup] };
}

/** One animal in an intake batch (GET /feedlot/intake-batches/{id}/animals). */
export interface BatchAnimalExit {
  exit_id: string; exit_type: "sold" | "culled" | "died"; exit_date: string; exit_weight_kg: number | null; price_per_kg: number | null;
  amount: number; reason: string | null; sale_batch_id: string | null; sale_batch_number: number | null;
}
export interface IntakeBatchAnimal {
  animal_id: string; tag: string; ear_tag: string | null; status: string; entry_weight_kg: number | null; current_weight_kg: number | null;
  received_on: string; exit: BatchAnimalExit | null;
}
export interface IntakeBatchAnimals {
  batch_id: string; name: string; head_purchased: number; head_registered: number; head_exited: number; head_on_farm: number;
  animals: IntakeBatchAnimal[];
}
/** One sold animal in a sale batch (GET /feedlot/sale-batches/{id}/animals). */
export interface SaleBatchAnimal {
  exit_id: string; animal_id: string; tag: string; exit_type: string; exit_date: string; exit_weight_kg: number | null; price_per_kg: number | null;
  amount: number; customer_id: string | null; customer_name: string | null; salesperson: string | null; payment: "cash" | "credit";
  settled_amount: number; locked_reason: string | null; intake_batch_id: string | null; intake_batch_name: string | null;
}
export interface SaleBatchAnimals {
  batch_id: string; batch_number: number; sold_on: string; head_sold: number; total_weight_kg: number; total_amount: number;
  animals: SaleBatchAnimal[];
}
/** Everything a money-affecting change can touch, so the screens that show it refresh. */
export const MONEY_KEYS = ["feedlot", "receivables", "finance-summary", "finance-transactions", "livestock", "customers"];
