"use client";

import { useEffect, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { AdminShell } from "@/components/admin-shell";
import { Can } from "@/components/can";
import { Card, StatCard, Button, Input, Select, Modal, ErrorState, EmptyState } from "@/components/ui";
import { apiFetch, ApiError } from "@/lib/api";
import type { FinanceTransaction, FinanceSummary, ProfitabilityReport } from "@/lib/types";
import { clsx } from "clsx";
import { useCycle } from "@/lib/cycle-context";
import { formatDate } from "@/lib/format";
import type { EstimatedCostItem, EstimatedCosts, FinanceBasis } from "@/lib/finance-accounts-types";
import {
  BalanceSheetView, BasisToggle, CashAccountsView, CashFlowView, FORMAL_TABS, FixedAssetsView, FundingView, GeneralLedgerView, IncomeStatementView,
  MANAGEMENT_TABS, PAYMENT_ACCOUNT_OPTIONS, ReviewCostModal, TrialBalanceView, readStoredBasis, storeBasis,
} from "@/components/finance-accounts";
import { EXPENSE_CATEGORIES, INCOME_CATEGORIES, categoriesFor, categoryLabel } from "@/lib/finance-categories";

type Tab = (typeof MANAGEMENT_TABS)[number] | (typeof FORMAL_TABS)[number];

const ACTIVITIES = ["livestock", "feedlot", "dairy", "crops", "fodder", "poultry", "fish", "rabbits", "training", "general"] as const;

interface TxnBody {
  transaction_type: string; category: string; amount: string; transaction_date: string; description?: string;
  farm_id?: string; activity?: string; production_cycle_id?: string | null; payment_account?: string;
}
interface ActivityRow { activity: string; income: number; expense: number; net: number; margin_pct: number | null }
interface FarmRow { farm_id: string | null; farm_name: string; income: number; expense: number; net: number }
interface ActivityReport {
  totals: { income: number; expense: number; net: number; margin_pct: number | null };
  by_activity: ActivityRow[]; by_farm: FarmRow[]; by_month: { month: string; income: number; expense: number; net: number }[];
}
interface FarmOption { id: string; name: string }
const money = (n: number) => new Intl.NumberFormat("en-KE", { maximumFractionDigits: 0 }).format(n);

function firstOfMonth() {
  const d = new Date();
  return new Date(d.getFullYear(), d.getMonth(), 1).toISOString().slice(0, 10);
}
function today() {
  return new Date().toISOString().slice(0, 10);
}

export default function FinancePage() {
  const { cycles } = useCycle();
  const [basis, setBasis] = useState<FinanceBasis>("management");
  const [tab, setTab] = useState<Tab>("Summary");
  const [startDate, setStartDate] = useState(firstOfMonth());
  const [endDate, setEndDate] = useState(today());
  const [reviewing, setReviewing] = useState<EstimatedCostItem | null>(null);
  const [investmentsAsExpenses, setInvestmentsAsExpenses] = useState(false);

  // Remember which view the person last used (management stays the default).
  useEffect(() => {
    const stored = readStoredBasis();
    if (stored === "formal") { setBasis("formal"); setTab(FORMAL_TABS[0]); }
  }, []);
  const switchBasis = (next: FinanceBasis) => {
    setBasis(next);
    storeBasis(next);
    setTab(next === "formal" ? FORMAL_TABS[0] : MANAGEMENT_TABS[0]);
  };
  const tabs: readonly Tab[] = basis === "formal" ? FORMAL_TABS : MANAGEMENT_TABS;
  const [modalOpen, setModalOpen] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const queryClient = useQueryClient();

  const summaryQuery = useQuery<FinanceSummary>({
    queryKey: ["finance-summary", startDate, endDate, investmentsAsExpenses],
    queryFn: () => apiFetch<FinanceSummary>(`/api/v1/finance/summary?start_date=${startDate}&end_date=${endDate}${investmentsAsExpenses ? "&investments_as_expenses=true" : ""}`),
    enabled: tab === "Summary",
  });
  const transactionsQuery = useQuery<FinanceTransaction[]>({
    queryKey: ["finance-transactions"],
    queryFn: () => apiFetch<FinanceTransaction[]>("/api/v1/finance/transactions"),
    enabled: tab === "Transactions",
  });
  const estimatedQuery = useQuery<EstimatedCosts>({
    queryKey: ["finance-estimated"],
    queryFn: () => apiFetch<EstimatedCosts>("/api/v1/finance/stock-costs/estimated"),
    enabled: basis === "management" && (tab === "Transactions" || tab === "Summary"),
  });
  const estimatedByTxn = new Map((estimatedQuery.data?.items ?? []).map((i) => [i.finance_transaction_id, i]));
  const profitabilityQuery = useQuery<ProfitabilityReport>({
    queryKey: ["profitability"],
    queryFn: () => apiFetch<ProfitabilityReport>("/api/v1/reports/profitability"),
    enabled: tab === "Profitability",
  });

  const [reportFarm, setReportFarm] = useState("");
  const [reportActivity, setReportActivity] = useState("");
  const farmsQuery = useQuery<FarmOption[]>({ queryKey: ["farms"], queryFn: () => apiFetch<FarmOption[]>("/api/v1/farms") });
  const activityQuery = useQuery<ActivityReport>({
    queryKey: ["finance-by-activity", startDate, endDate, reportFarm, reportActivity],
    queryFn: () => apiFetch<ActivityReport>(
      `/api/v1/finance/profitability?start_date=${startDate}&end_date=${endDate}${reportFarm ? `&farm_id=${reportFarm}` : ""}${reportActivity ? `&activity=${reportActivity}` : ""}`),
    enabled: tab === "By activity & farm",
  });

  const createTransaction = useMutation({
    mutationFn: (body: TxnBody) =>
      apiFetch("/api/v1/finance/transactions", { method: "POST", body: JSON.stringify(body) }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["finance-transactions"] });
      queryClient.invalidateQueries({ queryKey: ["finance-summary"] });
      setModalOpen(false);
      setFormError(null);
    },
    onError: (err) => setFormError(err instanceof ApiError ? err.message : "Failed to record transaction"),
  });

  return (
    <AdminShell>
      <div className="mb-3 flex items-center justify-between">
        <div>
          <h1 className="font-display text-2xl text-forest">Finance</h1>
          <p className="text-sm text-muted">
            {basis === "formal"
              ? "Formal double-entry accounts, built from the same records."
              : "Income, expenses, and per-animal profitability."}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <BasisToggle value={basis} onChange={switchBasis} />
          <Can permission="finance.create"><Button onClick={() => { setFormError(null); setModalOpen(true); }}>+ Record transaction</Button></Can>
        </div>
      </div>

      <div className="mb-3 flex gap-1 border-b border-hairline">
        {tabs.map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={clsx(
              "border-b-2 px-4 py-2 text-sm font-medium transition-colors",
              tab === t ? "border-brass text-forest" : "border-transparent text-muted hover:text-ink",
            )}
          >
            {t}
          </button>
        ))}
      </div>

      {basis === "management" && tab === "Cash flow" && (
        <CashFlowView start={startDate} end={endDate} onStart={setStartDate} onEnd={setEndDate} />
      )}
      {basis === "formal" && tab === "Trial balance" && <TrialBalanceView asOf={endDate} onAsOf={setEndDate} />}
      {basis === "formal" && tab === "Income statement" && (
        <IncomeStatementView start={startDate} end={endDate} onStart={setStartDate} onEnd={setEndDate} />
      )}
      {basis === "formal" && tab === "Balance sheet" && <BalanceSheetView asOf={endDate} onAsOf={setEndDate} />}
      {basis === "formal" && tab === "Cash & bank" && <CashAccountsView asOf={endDate} onAsOf={setEndDate} />}
      {basis === "formal" && tab === "Fixed assets" && <FixedAssetsView asOf={endDate} onAsOf={setEndDate} />}
      {basis === "formal" && tab === "General ledger" && (
        <GeneralLedgerView start={startDate} end={endDate} onStart={setStartDate} onEnd={setEndDate} />
      )}
      {basis === "formal" && tab === "Funding & transfers" && <FundingView />}

      {tab === "Summary" && (
        <div>
          <div className="mb-2 flex items-end gap-3">
            <Input id="start-date" label="From" type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} />
            <Input id="end-date" label="To" type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} />
          </div>

          {summaryQuery.error && (
            <ErrorState message={summaryQuery.error instanceof ApiError ? summaryQuery.error.message : "Failed to load summary"} />
          )}
          {summaryQuery.data && (
            <>
              {Number(summaryQuery.data.estimated_expense ?? 0) > 0 && (
                <p className="mb-2 rounded-md border border-brass/40 bg-brass/10 px-3 py-2 text-sm text-ink">
                  KES {Number(summaryQuery.data.estimated_expense).toLocaleString()} of these expenses is stock used at an <em>estimated</em> cost.{" "}
                  <button type="button" className="font-medium text-forest underline" onClick={() => setTab("Transactions")}>Review estimated costs</button>
                </p>
              )}
              {(Number(summaryQuery.data.capital_purchases ?? 0) > 0 || Number(summaryQuery.data.asset_sale_proceeds ?? 0) > 0
                || summaryQuery.data.expense_by_category["depreciation"] !== undefined) && (
                <div className="mb-3 rounded-md border border-hairline bg-white/60 px-3 py-2 text-sm text-ink">
                  {summaryQuery.data.investments_as_expenses ? (
                    <p>
                      Asset purchases are counted in full as expenses (KES {Number(summaryQuery.data.capital_purchases ?? 0).toLocaleString()} in this range), and there is no depreciation.
                    </p>
                  ) : (
                    <p>
                      Assets are treated as <strong>investments</strong>: the KES {Number(summaryQuery.data.capital_purchases ?? 0).toLocaleString()} spent on assets in this range is not
                      an expense. Their depreciation is (KES {Number(summaryQuery.data.expense_by_category["depreciation"] ?? 0).toLocaleString()}). Selling an asset counts the price as
                      income and its book value as a cost, so only the gain or loss affects profit.
                    </p>
                  )}
                  <label className="mt-2 flex items-center gap-2 text-xs text-muted">
                    <input type="checkbox" checked={investmentsAsExpenses} onChange={(e) => setInvestmentsAsExpenses(e.target.checked)} />
                    Count asset purchases as expenses instead (the old way)
                  </label>
                </div>
              )}
              <div className="grid grid-cols-1 gap-2 md:grid-cols-3">
                <StatCard label="Income" value={`KES ${Number(summaryQuery.data.total_income).toLocaleString()}`} />
                <StatCard label="Expenses" value={`KES ${Number(summaryQuery.data.total_expense).toLocaleString()}`} />
                <StatCard label="Net" value={`KES ${Number(summaryQuery.data.net_income).toLocaleString()}`} />
              </div>
              <div className="mt-2 grid grid-cols-1 gap-2 md:grid-cols-2">
                <Card>
                  <h2 className="mb-3 font-display text-lg text-forest">Income by category</h2>
                  {Object.keys(summaryQuery.data.income_by_category).length === 0 ? (
                    <p className="text-sm text-muted">No income in this range.</p>
                  ) : (
                    <dl className="space-y-2 text-sm">
                      {Object.entries(summaryQuery.data.income_by_category).map(([cat, amount]) => (
                        <div key={cat} className="flex justify-between border-b border-hairline/60 pb-2 capitalize">
                          <dt className="text-muted">{cat.replace(/_/g, " ")}</dt>
                          <dd className="font-medium text-ink">KES {Number(amount).toLocaleString()}</dd>
                        </div>
                      ))}
                    </dl>
                  )}
                </Card>
                <Card>
                  <h2 className="mb-3 font-display text-lg text-forest">Expenses by category</h2>
                  {Object.keys(summaryQuery.data.expense_by_category).length === 0 ? (
                    <p className="text-sm text-muted">No expenses in this range.</p>
                  ) : (
                    <dl className="space-y-2 text-sm">
                      {Object.entries(summaryQuery.data.expense_by_category).map(([cat, amount]) => (
                        <div key={cat} className="flex justify-between border-b border-hairline/60 pb-2 capitalize">
                          <dt className="text-muted">{cat.replace(/_/g, " ")}</dt>
                          <dd className="font-medium text-ink">KES {Number(amount).toLocaleString()}</dd>
                        </div>
                      ))}
                    </dl>
                  )}
                </Card>
              </div>
            </>
          )}
        </div>
      )}

      {tab === "Transactions" && (
        <Card>
          {transactionsQuery.isLoading && <p className="text-sm text-muted">Loading…</p>}
          {transactionsQuery.data && transactionsQuery.data.length === 0 && (
            <EmptyState title="No transactions yet" body="Transactions from sales, acquisitions, and manual entries appear here." />
          )}
          {transactionsQuery.data && transactionsQuery.data.length > 0 && (
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-hairline text-xs uppercase tracking-wider text-muted">
                  <th className="pb-2 font-medium">Date</th>
                  <th className="pb-2 font-medium">Type</th>
                  <th className="pb-2 font-medium">Category</th>
                  <th className="pb-2 font-medium">Amount</th>
                  <th className="pb-2 font-medium">Cycle</th>
                  <th className="pb-2 font-medium">Description</th>
                </tr>
              </thead>
              <tbody>
                {transactionsQuery.data.map((t) => (
                  <tr key={t.id} className="border-b border-hairline/60 last:border-0">
                    <td className="py-2">{formatDate(t.transaction_date)}</td>
                    <td className={clsx("py-2 font-medium capitalize", t.transaction_type === "income" ? "text-moss" : "text-clay")}>
                      {t.transaction_type}
                    </td>
                    <td className="py-2 capitalize text-muted">{t.category.replace(/_/g, " ")}</td>
                    <td className="py-2 font-medium text-ink">KES {Number(t.amount).toLocaleString()}</td>
                    <td className="py-2 text-muted">{cycles.find((c) => c.id === (t.effective_cycle_id ?? t.production_cycle_id))?.name ?? "-"}</td>
                    <td className="py-2 text-muted">
                      {t.description ?? "-"}
                      {t.cost_estimated && (
                        <span className="ml-2 rounded-full bg-brass/20 px-2 py-0.5 text-xs font-medium text-ink" title="Priced from your oldest purchases because no cost was entered">Estimated</span>
                      )}
                      {t.cost_estimated && estimatedByTxn.get(t.id) && (
                        <Can permission="finance.create">
                          <button type="button" className="ml-2 text-xs font-medium text-forest underline" onClick={() => setReviewing(estimatedByTxn.get(t.id) ?? null)}>Review cost</button>
                        </Can>
                      )}
                      {t.cost_reviewed && <span className="ml-2 text-xs text-moss">Reviewed</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      )}

      {tab === "By activity & farm" && (
        <div>
          <div className="mb-3 flex flex-wrap items-end gap-3">
            <Input id="ba-start" label="From" type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} />
            <Input id="ba-end" label="To" type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} />
            <Select id="ba-farm" label="Sub-farm" value={reportFarm} onChange={(e) => setReportFarm(e.target.value)}>
              <option value="">All sub-farms</option>
              {(farmsQuery.data ?? []).map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
            </Select>
            <Select id="ba-act" label="Activity" value={reportActivity} onChange={(e) => setReportActivity(e.target.value)}>
              <option value="">All activities</option>
              {ACTIVITIES.map((a) => <option key={a} value={a}>{a}</option>)}
            </Select>
          </div>
          {activityQuery.error && <ErrorState message={activityQuery.error instanceof ApiError ? activityQuery.error.message : "Failed to load report"} />}
          {activityQuery.data && (
            <div className="space-y-2">
              <div className="grid grid-cols-3 gap-2">
                <StatCard label="Income (KES)" value={money(activityQuery.data.totals.income)} />
                <StatCard label="Expenses (KES)" value={money(activityQuery.data.totals.expense)} />
                <StatCard label="Net (KES)" value={money(activityQuery.data.totals.net)} hint={activityQuery.data.totals.margin_pct == null ? undefined : `${activityQuery.data.totals.margin_pct}% margin`} />
              </div>
              <Card>
                <h2 className="mb-3 font-display text-lg text-forest">By activity</h2>
                <table className="w-full text-sm"><thead><tr className="border-b border-hairline text-left text-xs uppercase text-muted">
                  <th className="py-2">Activity</th><th className="text-right">Income</th><th className="text-right">Expenses</th><th className="text-right">Net</th><th className="text-right">Margin</th></tr></thead>
                  <tbody>{activityQuery.data.by_activity.map((r) => (
                    <tr key={r.activity} className="border-b border-hairline/60"><td className="py-2 capitalize">{r.activity}</td>
                      <td className="text-right">{money(r.income)}</td><td className="text-right">{money(r.expense)}</td>
                      <td className={clsx("text-right font-medium", r.net < 0 && "text-clay")}>{money(r.net)}</td><td className="text-right">{r.margin_pct == null ? "-" : `${r.margin_pct}%`}</td></tr>))}</tbody></table>
                <p className="mt-2 text-xs text-muted">Entries recorded without an activity are grouped by their category where it is obvious (e.g. livestock sales), otherwise shown as “unassigned”.</p>
              </Card>
              <Card>
                <h2 className="mb-3 font-display text-lg text-forest">By sub-farm</h2>
                <table className="w-full text-sm"><tbody>{activityQuery.data.by_farm.map((r) => (
                  <tr key={r.farm_id ?? "none"} className="border-b border-hairline/60"><td className="py-2">{r.farm_name}</td>
                    <td className="text-right">{money(r.income)}</td><td className="text-right">{money(r.expense)}</td>
                    <td className={clsx("text-right font-medium", r.net < 0 && "text-clay")}>{money(r.net)}</td></tr>))}</tbody></table>
              </Card>
            </div>
          )}
        </div>
      )}

      {tab === "Profitability" && (
        <div>
          {profitabilityQuery.data && (
            <div className="mb-2 grid grid-cols-1 gap-2 md:grid-cols-2">
              <Card>
                <h2 className="mb-3 font-display text-lg text-forest">Most profitable</h2>
                {profitabilityQuery.data.most_profitable.length === 0 ? (
                  <p className="text-sm text-muted">No sold or priced animals yet.</p>
                ) : (
                  <ul className="space-y-2 text-sm">
                    {profitabilityQuery.data.most_profitable.map((a) => (
                      <li key={a.animal_id} className="flex justify-between border-b border-hairline/60 pb-2">
                        <span className="font-mono text-xs text-ink">{a.animal_number}</span>
                        <span className="font-medium text-moss">
                          KES {Number(a.profit).toLocaleString()} {!a.is_actual && <span className="text-muted">(est.)</span>}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </Card>
              <Card>
                <h2 className="mb-3 font-display text-lg text-forest">Least profitable</h2>
                {profitabilityQuery.data.least_profitable.length === 0 ? (
                  <p className="text-sm text-muted">No sold or priced animals yet.</p>
                ) : (
                  <ul className="space-y-2 text-sm">
                    {profitabilityQuery.data.least_profitable.map((a) => (
                      <li key={a.animal_id} className="flex justify-between border-b border-hairline/60 pb-2">
                        <span className="font-mono text-xs text-ink">{a.animal_number}</span>
                        <span className={clsx("font-medium", Number(a.profit) < 0 ? "text-clay" : "text-ink")}>
                          KES {Number(a.profit).toLocaleString()} {!a.is_actual && <span className="text-muted">(est.)</span>}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </Card>
            </div>
          )}

          <Card>
            <h2 className="mb-3 font-display text-lg text-forest">All animals</h2>
            {profitabilityQuery.data && profitabilityQuery.data.animals.length === 0 && (
              <p className="text-sm text-muted">No animals yet.</p>
            )}
            {profitabilityQuery.data && profitabilityQuery.data.animals.length > 0 && (
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-b border-hairline text-xs uppercase tracking-wider text-muted">
                    <th className="pb-2 font-medium">Animal</th>
                    <th className="pb-2 font-medium">Investment</th>
                    <th className="pb-2 font-medium">Sale / Expected</th>
                    <th className="pb-2 font-medium">Profit</th>
                  </tr>
                </thead>
                <tbody>
                  {profitabilityQuery.data.animals.map((a) => (
                    <tr key={a.animal_id} className="border-b border-hairline/60 last:border-0">
                      <td className="py-2 font-mono text-xs">{a.animal_number}</td>
                      <td className="py-2 text-muted">KES {Number(a.total_investment).toLocaleString()}</td>
                      <td className="py-2 text-muted">
                        {a.sale_price
                          ? `KES ${Number(a.sale_price).toLocaleString()}`
                          : a.expected_sale_price
                            ? `~KES ${Number(a.expected_sale_price).toLocaleString()}`
                            : "-"}
                      </td>
                      <td className={clsx("py-2 font-medium", a.profit && Number(a.profit) < 0 ? "text-clay" : "text-ink")}>
                        {a.profit ? `KES ${Number(a.profit).toLocaleString()}` : "-"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        </div>
      )}

      <ReviewCostModal item={reviewing} onClose={() => setReviewing(null)} />

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title="Record transaction">
        <TransactionForm error={formError} pending={createTransaction.isPending} farms={farmsQuery.data ?? []} onSubmit={(body) => createTransaction.mutate(body)} />
      </Modal>
    </AdminShell>
  );
}

function TransactionForm({
  onSubmit,
  error,
  pending,
  farms,
}: {
  onSubmit: (body: TxnBody) => void;
  farms: FarmOption[];
  error: string | null;
  pending: boolean;
}) {
  const [type, setType] = useState<"income" | "expense">("expense");
  const [category, setCategory] = useState<string>(EXPENSE_CATEGORIES[0]);
  const [paymentAccount, setPaymentAccount] = useState("");
  const [amount, setAmount] = useState("");
  const [date, setDate] = useState(today());
  const [description, setDescription] = useState("");
  const [farmId, setFarmId] = useState("");
  const [activity, setActivity] = useState("");
  const { current, cycles } = useCycle();
  const [cycle, setCycle] = useState(current && current.status !== "closed" ? current.id : "");
  const open = cycles.filter((c) => c.status !== "closed");

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit({ transaction_type: type, category, amount, transaction_date: date, description: description || undefined, farm_id: farmId || undefined, activity: activity || undefined, production_cycle_id: cycle || null, payment_account: paymentAccount || undefined });
      }}
      className="space-y-3"
    >
      {error && <ErrorState message={error} />}
      <Select id="txn-type" label="Type" value={type} onChange={(e) => {
        const next = e.target.value as "income" | "expense";
        setType(next);
        if (!categoriesFor(next).includes(category)) setCategory(categoriesFor(next)[0]);      // offer a category that fits the type
      }}>
        <option value="income">Income</option>
        <option value="expense">Expense</option>
      </Select>
      <Select id="txn-category" label="Category" value={category} onChange={(e) => setCategory(e.target.value)}>
        {[...(type === "income" ? [["Income categories", INCOME_CATEGORIES], ["Expense categories", EXPENSE_CATEGORIES]]
                                : [["Expense categories", EXPENSE_CATEGORIES], ["Income categories", INCOME_CATEGORIES]])].map(([label, list]) => (
          <optgroup key={label as string} label={label as string}>
            {(list as readonly string[]).map((c) => <option key={c} value={c}>{categoryLabel(c)}</option>)}
          </optgroup>
        ))}
      </Select>
      <Select id="txn-account" label={type === "income" ? "Received through" : "Paid through"} required value={paymentAccount} onChange={(e) => setPaymentAccount(e.target.value)}>
        <option value="">Choose…</option>
        {PAYMENT_ACCOUNT_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </Select>
      <div className="grid grid-cols-2 gap-4">
        <Input id="txn-amount" label="Amount (KES)" type="number" min="0" step="0.01" required value={amount} onChange={(e) => setAmount(e.target.value)} />
        <Input id="txn-date" label="Date" type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
      </div>
      <div className="grid grid-cols-2 gap-4">
        <Select id="txn-farm" label="Sub-farm (optional)" value={farmId} onChange={(e) => setFarmId(e.target.value)}>
          <option value="">Not specified</option>
          {farms.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
        </Select>
        <Select id="txn-activity" label="Activity (optional)" value={activity} onChange={(e) => setActivity(e.target.value)}>
          <option value="">Not specified</option>
          {ACTIVITIES.map((a) => <option key={a} value={a}>{a}</option>)}
        </Select>
      </div>
      {open.length > 0 && (
        <Select id="txn-cycle" label="Production cycle (optional)" value={cycle} onChange={(e) => setCycle(e.target.value)}>
          <option value="">Not in a cycle (shared cost)</option>
          {open.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.status})</option>)}
        </Select>)}
      <Input id="txn-description" label="Description" value={description} onChange={(e) => setDescription(e.target.value)} />
      <Button type="submit" disabled={pending} className="w-full">
        {pending ? "Recording…" : "Record transaction"}
      </Button>
    </form>
  );
}
