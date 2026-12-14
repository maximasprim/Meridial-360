"use client";

import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { Can } from "@/components/can";
import { Card, StatCard, Button, Input, Select, Modal, ErrorState, EmptyState } from "@/components/ui";
import { apiFetch, ApiError } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { PAYMENT_ACCOUNT_LABELS } from "@/lib/finance-accounts-types";
import type {
  AccountInfo, AssetNotInBooks, BalanceSheet, CashAccountsSummary, CashFlow, CashFlowRow, EquityEntry, EstimatedCostItem, ExpenseCandidate,
  FinanceBasis, FixedAssetsRegister, GeneralLedger, IncomeStatement, PaymentAccount, TrialBalance, UnclassifiedPayments,
} from "@/lib/finance-accounts-types";

/** Money from the API is a decimal string. Two decimals, thousands separators. */
export const fmt = (v: string | number) =>
  new Intl.NumberFormat("en-KE", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(Number(v));
const errMsg = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);
const today = () => new Date().toISOString().slice(0, 10);

export const MANAGEMENT_TABS = ["Summary", "Transactions", "Cash flow", "Profitability", "By activity & farm"] as const;
export const FORMAL_TABS = ["Trial balance", "Income statement", "Balance sheet", "Cash & bank", "Fixed assets", "General ledger", "Funding & transfers"] as const;

/** Options for "which account did the money move through". The API also accepts none (it is then shown as not yet classified). */
export const PAYMENT_ACCOUNT_OPTIONS = (Object.keys(PAYMENT_ACCOUNT_LABELS) as PaymentAccount[]).map((k) => ({ value: k, label: PAYMENT_ACCOUNT_LABELS[k] }));

// ------------------------------------------------------------------------------------------ the basis toggle
const BASIS_KEY = "finance-basis";

/** Reads the remembered choice (management by default) once, on the client. Storage can be unavailable: never throw. */
export function readStoredBasis(): FinanceBasis {
  try {
    return window.localStorage.getItem(BASIS_KEY) === "formal" ? "formal" : "management";
  } catch {
    return "management";
  }
}
export function storeBasis(basis: FinanceBasis) {
  try { window.localStorage.setItem(BASIS_KEY, basis); } catch { /* remembering the choice is a convenience only */ }
}

export function BasisToggle({ value, onChange }: { value: FinanceBasis; onChange: (b: FinanceBasis) => void }) {
  const options: { id: FinanceBasis; label: string; hint: string }[] = [
    { id: "management", label: "Management", hint: "Income, expenses and profit as you run the farm" },
    { id: "formal", label: "Formal accounts", hint: "Double-entry books: trial balance, income statement, balance sheet" },
  ];
  return (
    <div role="group" aria-label="Reporting basis" className="inline-flex rounded-md border border-hairline bg-paper p-0.5">
      {options.map((o) => (
        <button
          key={o.id} type="button" aria-pressed={value === o.id} title={o.hint} onClick={() => onChange(o.id)}
          className={clsx("rounded px-3 py-1.5 text-sm font-medium transition-colors",
            value === o.id ? "bg-forest text-paper" : "text-muted hover:text-ink")}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

function DateRange({ start, end, onStart, onEnd, id }: { start: string; end: string; onStart: (v: string) => void; onEnd: (v: string) => void; id: string }) {
  return (
    <div className="mb-4 flex flex-wrap items-end gap-3">
      <Input id={`${id}-from`} label="From" type="date" value={start} onChange={(e) => onStart(e.target.value)} />
      <Input id={`${id}-to`} label="To" type="date" value={end} onChange={(e) => onEnd(e.target.value)} />
    </div>
  );
}

function BalanceBadge({ ok, okText, badText }: { ok: boolean; okText: string; badText: string }) {
  return (
    <span className={clsx("rounded-full px-2.5 py-0.5 text-xs font-medium", ok ? "bg-moss/15 text-moss" : "bg-clay/15 text-clay")}>
      {ok ? okText : badText}
    </span>
  );
}

const th = "pb-2 font-medium";
const money = "text-right tabular-nums";

// ------------------------------------------------------------------------------------------------ cash flow
function CashRows({ rows, empty }: { rows: CashFlowRow[]; empty: string }) {
  if (rows.length === 0) return <p className="text-sm text-muted">{empty}</p>;
  return (
    <dl className="space-y-2 text-sm">
      {rows.map((r) => (
        <div key={r.bucket} className="flex justify-between border-b border-hairline/60 pb-2">
          <dt className="text-muted">{r.label}</dt>
          <dd className="font-medium text-ink tabular-nums">{fmt(r.amount)}</dd>
        </div>
      ))}
    </dl>
  );
}

export function CashFlowView({ start, end, onStart, onEnd }: { start: string; end: string; onStart: (v: string) => void; onEnd: (v: string) => void }) {
  const q = useQuery<CashFlow>({
    queryKey: ["finance-cash-flow", start, end],
    queryFn: () => apiFetch<CashFlow>(`/api/v1/finance/cash-flow?start_date=${start}&end_date=${end}`),
    enabled: !!start && !!end && end >= start,
  });
  return (
    <div>
      <DateRange id="cf" start={start} end={end} onStart={onStart} onEnd={onEnd} />
      <p className="mb-4 max-w-3xl text-sm text-muted">
        Money that actually moved. Stock counts here on the day the order was <em>paid</em>, not when it is later used up
        (the Summary shows it when used). Customer credit counts when the customer pays.
      </p>
      {q.error && <ErrorState message={errMsg(q.error, "Failed to load cash flow")} />}
      {q.data && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 gap-4 md:grid-cols-4">
            <StatCard label="Opening cash (KES)" value={fmt(q.data.opening_cash)} />
            <StatCard label="Cash in (KES)" value={fmt(q.data.total_cash_in)} />
            <StatCard label="Cash out (KES)" value={fmt(q.data.total_cash_out)} />
            <StatCard label="Closing cash (KES)" value={fmt(q.data.closing_cash)}
              hint={Number(q.data.closing_cash) < 0 ? "Negative: record the opening balance or capital in Formal accounts → Funding & transfers" : undefined} />
          </div>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <Card>
              <h2 className="mb-3 font-display text-lg text-forest">Cash in</h2>
              <CashRows rows={q.data.cash_in} empty="No money received in this range." />
            </Card>
            <Card>
              <h2 className="mb-3 font-display text-lg text-forest">Cash out</h2>
              <CashRows rows={q.data.cash_out} empty="No money paid out in this range." />
            </Card>
          </div>
          {q.data.accounts.length > 0 && (
            <Card>
              <h2 className="mb-1 font-display text-lg text-forest">By account</h2>
              <p className="mb-3 text-xs text-muted">Transfers move money between your own accounts, so they are shown apart and never count as cash in or out.</p>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-hairline text-left text-xs uppercase tracking-wider text-muted">
                      <th className={th}>Account</th><th className={clsx(th, "text-right")}>Opening</th><th className={clsx(th, "text-right")}>In</th>
                      <th className={clsx(th, "text-right")}>Out</th><th className={clsx(th, "text-right")}>Transfers</th><th className={clsx(th, "text-right")}>Closing</th>
                    </tr>
                  </thead>
                  <tbody>
                    {q.data.accounts.map((a) => (
                      <tr key={a.code} className="border-b border-hairline/60">
                        <td className="py-2">{a.name}</td>
                        <td className={clsx("py-2", money)}>{fmt(a.opening)}</td><td className={clsx("py-2", money)}>{fmt(a.money_in)}</td>
                        <td className={clsx("py-2", money)}>{fmt(a.money_out)}</td>
                        <td className={clsx("py-2", money)}>{fmt(Number(a.transfers_in) - Number(a.transfers_out))}</td>
                        <td className={clsx("py-2 font-medium", money)}>{fmt(a.closing)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}
          {(q.data.investing_in.length > 0 || q.data.investing_out.length > 0) && (
            <Card>
              <h2 className="mb-1 font-display text-lg text-forest">Investments</h2>
              <p className="mb-3 text-xs text-muted">Assets you keep for years. Buying one is not an expense; it is spread over its life as depreciation in the Formal accounts.</p>
              <CashRows rows={[...q.data.investing_in, ...q.data.investing_out.map((r) => ({ ...r, label: `${r.label} (out)` }))]} empty="" />
            </Card>
          )}
          {(q.data.owner_in.length > 0 || q.data.owner_out.length > 0) && (
            <Card>
              <h2 className="mb-3 font-display text-lg text-forest">Owner&apos;s money and loans (not income or expense)</h2>
              <CashRows rows={[...q.data.owner_in, ...q.data.owner_out.map((r) => ({ ...r, label: `${r.label} (out)` }))]} empty="" />
            </Card>
          )}
        </div>
      )}
    </div>
  );
}

// -------------------------------------------------------------------------------------------- formal accounts
export function TrialBalanceView({ asOf, onAsOf }: { asOf: string; onAsOf: (v: string) => void }) {
  const q = useQuery<TrialBalance>({
    queryKey: ["finance-trial-balance", asOf],
    queryFn: () => apiFetch<TrialBalance>(`/api/v1/finance/accounts/trial-balance?as_of=${asOf}`),
    enabled: !!asOf,
  });
  return (
    <div>
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <Input id="tb-asof" label="As at" type="date" value={asOf} onChange={(e) => onAsOf(e.target.value)} />
        {q.data && <BalanceBadge ok={q.data.balanced} okText="Debits equal credits" badText="Out of balance" />}
      </div>
      {q.error && <ErrorState message={errMsg(q.error, "Failed to load trial balance")} />}
      {q.data && (
        <Card>
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-hairline text-left text-xs uppercase tracking-wider text-muted">
                <th className={th}>Code</th><th className={th}>Account</th><th className={clsx(th, "text-right")}>Debit</th><th className={clsx(th, "text-right")}>Credit</th>
              </tr>
            </thead>
            <tbody>
              {q.data.rows.map((r) => (
                <tr key={r.code} className="border-b border-hairline/60">
                  <td className="py-2 font-mono text-xs text-muted">{r.code}</td><td className="py-2">{r.name}</td>
                  <td className={clsx("py-2", money)}>{Number(r.debit) ? fmt(r.debit) : ""}</td>
                  <td className={clsx("py-2", money)}>{Number(r.credit) ? fmt(r.credit) : ""}</td>
                </tr>
              ))}
              <tr className="font-medium">
                <td className="py-2" colSpan={2}>Total</td>
                <td className={clsx("py-2", money)}>{fmt(q.data.total_debit)}</td><td className={clsx("py-2", money)}>{fmt(q.data.total_credit)}</td>
              </tr>
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}

function StatementBlock({ title, rows, total, totalLabel }: { title: string; rows: { code: string; name: string; amount: string }[]; total: string; totalLabel: string }) {
  return (
    <div className="mb-5">
      <h3 className="mb-2 text-xs font-medium uppercase tracking-wider text-muted">{title}</h3>
      {rows.length === 0 && <p className="text-sm text-muted">Nothing in this range.</p>}
      {rows.map((r) => (
        <div key={r.code} className="flex justify-between border-b border-hairline/60 py-1.5 text-sm">
          <span>{r.name}</span><span className="tabular-nums">{fmt(r.amount)}</span>
        </div>
      ))}
      <div className="flex justify-between py-1.5 text-sm font-medium"><span>{totalLabel}</span><span className="tabular-nums">{fmt(total)}</span></div>
    </div>
  );
}

export function IncomeStatementView({ start, end, onStart, onEnd }: { start: string; end: string; onStart: (v: string) => void; onEnd: (v: string) => void }) {
  const q = useQuery<IncomeStatement>({
    queryKey: ["finance-income-statement", start, end],
    queryFn: () => apiFetch<IncomeStatement>(`/api/v1/finance/accounts/income-statement?start_date=${start}&end_date=${end}`),
    enabled: !!start && !!end && end >= start,
  });
  return (
    <div>
      <DateRange id="is" start={start} end={end} onStart={onStart} onEnd={onEnd} />
      {q.error && <ErrorState message={errMsg(q.error, "Failed to load income statement")} />}
      {q.data && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <Card>
            <h2 className="mb-3 font-display text-lg text-forest">Income statement</h2>
            <StatementBlock title="Revenue" rows={q.data.revenue} total={q.data.total_revenue} totalLabel="Total revenue" />
            <StatementBlock title="Expenses" rows={q.data.expenses} total={q.data.total_expense} totalLabel="Total expenses" />
            <div className={clsx("flex justify-between border-t border-hairline pt-2 text-base font-medium", Number(q.data.net_profit) < 0 && "text-clay")}>
              <span>Net profit</span><span className="tabular-nums">{fmt(q.data.net_profit)}</span>
            </div>
          </Card>
          <Card>
            <h2 className="mb-1 font-display text-lg text-forest">Why this differs from the Management profit</h2>
            <p className="mb-3 text-xs text-muted">Every difference between the two views is listed here, so nothing is hidden.</p>
            <div className="flex justify-between border-b border-hairline/60 py-1.5 text-sm"><span>Management net profit</span><span className="tabular-nums">{fmt(q.data.reconciliation.management_net)}</span></div>
            {q.data.reconciliation.items.map((i) => (
              <div key={i.label} className="flex justify-between gap-4 border-b border-hairline/60 py-1.5 text-sm">
                <span className="text-muted">{i.label}</span><span className="whitespace-nowrap tabular-nums">{fmt(i.amount)}</span>
              </div>
            ))}
            <div className="flex justify-between py-1.5 text-sm font-medium"><span>Formal net profit</span><span className="tabular-nums">{fmt(q.data.reconciliation.formal_net)}</span></div>
            {Number(q.data.reconciliation.unexplained) !== 0 && (
              <p className="mt-2 text-xs text-clay">Unexplained difference: {fmt(q.data.reconciliation.unexplained)}. Please report this.</p>
            )}
          </Card>
          {q.data.asset_disposals && q.data.asset_disposals.items.length > 0 && (
            <Card className="lg:col-span-2">
              <h2 className="mb-1 font-display text-lg text-forest">Gains and losses on assets sold or written off</h2>
              <p className="mb-3 text-xs text-muted">What each asset brought in, against what it was worth on the books (cost less depreciation to the day it left).</p>
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-hairline text-left text-xs uppercase tracking-wider text-muted">
                    <th className={th}>Asset</th><th className={th}>Date</th><th className={clsx(th, "text-right")}>Proceeds</th>
                    <th className={clsx(th, "text-right")}>Book value</th><th className={clsx(th, "text-right")}>Gain / (loss)</th>
                  </tr>
                </thead>
                <tbody>
                  {q.data.asset_disposals.items.map((d) => (
                    <tr key={d.asset_id} className="border-b border-hairline/60">
                      <td className="py-2">{d.asset_number} · {d.name}{d.method ? <span className="text-muted"> ({d.method})</span> : null}</td>
                      <td className="py-2">{d.disposed_on ? formatDate(d.disposed_on) : ""}</td>
                      <td className={clsx("py-2", money)}>{fmt(d.proceeds)}</td><td className={clsx("py-2", money)}>{fmt(d.book_value)}</td>
                      <td className={clsx("py-2 font-medium", money, Number(d.gain_loss) < 0 && "text-clay")}>{fmt(d.gain_loss)}</td>
                    </tr>
                  ))}
                  <tr className="font-medium"><td className="py-2" colSpan={4}>Net gain / (loss)</td>
                    <td className={clsx("py-2", money, Number(q.data.asset_disposals.net_gain_loss) < 0 && "text-clay")}>{fmt(q.data.asset_disposals.net_gain_loss)}</td></tr>
                </tbody>
              </table>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}

export function BalanceSheetView({ asOf, onAsOf }: { asOf: string; onAsOf: (v: string) => void }) {
  const q = useQuery<BalanceSheet>({
    queryKey: ["finance-balance-sheet", asOf],
    queryFn: () => apiFetch<BalanceSheet>(`/api/v1/finance/accounts/balance-sheet?as_of=${asOf}`),
    enabled: !!asOf,
  });
  const d = q.data;
  return (
    <div>
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <Input id="bs-asof" label="As at" type="date" value={asOf} onChange={(e) => onAsOf(e.target.value)} />
        {d && <BalanceBadge ok={d.balanced} okText="Assets = liabilities + equity" badText="Does not balance" />}
      </div>
      {q.error && <ErrorState message={errMsg(q.error, "Failed to load balance sheet")} />}
      {d && (
        <>
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Card>
              <h2 className="mb-3 font-display text-lg text-forest">Assets</h2>
              <StatementBlock title="What the farm has" rows={d.assets} total={d.total_assets} totalLabel="Total assets" />
              {d.assets.some((a) => a.code === "1000" && Number(a.amount) < 0) && (
                <p className="text-xs text-clay">Cash is negative because no opening balance or owner capital has been recorded. Add it under Owner&apos;s equity.</p>
              )}
            </Card>
            <Card>
              <h2 className="mb-3 font-display text-lg text-forest">Liabilities and equity</h2>
              <StatementBlock title="What the farm owes" rows={d.liabilities} total={d.total_liabilities} totalLabel="Total liabilities" />
              <StatementBlock title="Owner's equity" rows={d.equity} total={d.total_equity} totalLabel="Total equity" />
              <div className="flex justify-between border-t border-hairline pt-2 text-sm font-medium">
                <span>Total liabilities and equity</span><span className="tabular-nums">{fmt(d.total_liabilities_and_equity)}</span>
              </div>
            </Card>
          </div>
          {d.inventory_check?.comparable && Number(d.inventory_check.difference) !== 0 && (
            <p className="mt-3 text-xs text-muted">
              Inventory in the books is {fmt(d.inventory_check.ledger_value)}; the stock valuation report shows {fmt(d.inventory_check.stock_valuation_today)}.
              The gap comes from stock used at a cost that differs from the purchase price, or stock changes with no cost.
            </p>
          )}
        </>
      )}
    </div>
  );
}

export function GeneralLedgerView({ start, end, onStart, onEnd }: { start: string; end: string; onStart: (v: string) => void; onEnd: (v: string) => void }) {
  const [account, setAccount] = useState("1000");
  const chart = useQuery<AccountInfo[]>({ queryKey: ["finance-chart"], queryFn: () => apiFetch<AccountInfo[]>("/api/v1/finance/accounts/chart") });
  const q = useQuery<GeneralLedger>({
    queryKey: ["finance-ledger", account, start, end],
    queryFn: () => apiFetch<GeneralLedger>(`/api/v1/finance/accounts/ledger?account=${account}&start_date=${start}&end_date=${end}`),
    enabled: !!start && !!end && end >= start,
  });
  return (
    <div>
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <Select id="gl-account" label="Account" value={account} onChange={(e) => setAccount(e.target.value)}>
          {(chart.data ?? []).map((a) => <option key={a.code} value={a.code}>{a.code} · {a.name}</option>)}
        </Select>
        <Input id="gl-from" label="From" type="date" value={start} onChange={(e) => onStart(e.target.value)} />
        <Input id="gl-to" label="To" type="date" value={end} onChange={(e) => onEnd(e.target.value)} />
      </div>
      {q.error && <ErrorState message={errMsg(q.error, "Failed to load ledger")} />}
      {q.data && (
        <Card>
          <div className="mb-2 flex justify-between text-sm"><span className="text-muted">Opening balance</span><span className="font-medium tabular-nums">{fmt(q.data.opening_balance)}</span></div>
          {q.data.rows.length === 0 ? <p className="py-3 text-sm text-muted">No entries in this range.</p> : (
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-hairline text-left text-xs uppercase tracking-wider text-muted">
                  <th className={th}>Date</th><th className={th}>Entry</th><th className={clsx(th, "text-right")}>Debit</th><th className={clsx(th, "text-right")}>Credit</th><th className={clsx(th, "text-right")}>Balance</th>
                </tr>
              </thead>
              <tbody>
                {q.data.rows.map((r, i) => (
                  <tr key={`${r.date}-${i}`} className="border-b border-hairline/60">
                    <td className="py-2">{formatDate(r.date)}</td><td className="py-2 text-muted">{r.memo}</td>
                    <td className={clsx("py-2", money)}>{Number(r.debit) ? fmt(r.debit) : ""}</td>
                    <td className={clsx("py-2", money)}>{Number(r.credit) ? fmt(r.credit) : ""}</td>
                    <td className={clsx("py-2 font-medium", money)}>{fmt(r.balance)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div className="mt-2 flex justify-between border-t border-hairline pt-2 text-sm"><span className="text-muted">Closing balance</span><span className="font-medium tabular-nums">{fmt(q.data.closing_balance)}</span></div>
        </Card>
      )}
    </div>
  );
}

const FUNDING_LABELS: Record<string, string> = {
  opening_balance: "Opening balance", capital_contribution: "Capital introduced", drawing: "Drawings",
  loan_received: "Loan received", loan_repayment: "Loan repayment (principal)", transfer: "Transfer between accounts",
};
const accountName = (a: PaymentAccount | null) => (a ? PAYMENT_ACCOUNT_LABELS[a] : "Not classified");
const REFRESH_AFTER_CASH_CHANGE = [
  "finance-equity", "finance-cash-accounts", "finance-unclassified", "finance-cash-flow", "finance-balance-sheet",
  "finance-trial-balance", "finance-ledger", "finance-income-statement", "finance-fixed-assets",
];

export function FundingView() {
  const qc = useQueryClient();
  const [type, setType] = useState("opening_balance");
  const [account, setAccount] = useState<PaymentAccount | "">("");
  const [toAccount, setToAccount] = useState<PaymentAccount | "">("");
  const [amount, setAmount] = useState("");
  const [date, setDate] = useState(today());
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const list = useQuery<EquityEntry[]>({ queryKey: ["finance-equity"], queryFn: () => apiFetch<EquityEntry[]>("/api/v1/finance/equity-entries") });
  const isTransfer = type === "transfer";
  const add = useMutation({
    mutationFn: () => apiFetch("/api/v1/finance/equity-entries", {
      method: "POST",
      body: JSON.stringify({ entry_type: type, amount, entry_date: date, note: note || null, payment_account: account || null, to_account: isTransfer ? toAccount || null : null }),
    }),
    onSuccess: () => {
      setAmount(""); setNote(""); setError(null);
      REFRESH_AFTER_CASH_CHANGE.forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
    },
    onError: (e) => setError(errMsg(e, "Failed to save")),
  });
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      <Card>
        <h2 className="mb-1 font-display text-lg text-forest">Funding and transfers</h2>
        <p className="mb-3 text-xs text-muted">
          Money that moves without being income or expense: what the farm started with, money you put in or take out, loans (the repayment of the
          loan itself, not its interest), and moving money between cash, bank and M-Pesa. Entries cannot be edited; fix a mistake with an opposite entry.
        </p>
        <Can permission="finance.create">
          <form onSubmit={(e) => { e.preventDefault(); add.mutate(); }} className="space-y-3">
            {error && <ErrorState message={error} />}
            <Select id="fund-type" label="Type" value={type} onChange={(e) => setType(e.target.value)}>
              {Object.entries(FUNDING_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </Select>
            <div className="grid grid-cols-2 gap-3">
              <Select id="fund-account" label={isTransfer ? "From" : "Account"} required value={account} onChange={(e) => setAccount(e.target.value as PaymentAccount | "")}>
                <option value="">Choose…</option>
                {PAYMENT_ACCOUNT_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </Select>
              {isTransfer && (
                <Select id="fund-to" label="To" required value={toAccount} onChange={(e) => setToAccount(e.target.value as PaymentAccount | "")}>
                  <option value="">Choose…</option>
                  {PAYMENT_ACCOUNT_OPTIONS.filter((o) => o.value !== account).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </Select>
              )}
            </div>
            <div className="grid grid-cols-2 gap-3">
              <Input id="fund-amount" label="Amount (KES)" type="number" min="0" step="0.01" required value={amount} onChange={(e) => setAmount(e.target.value)} />
              <Input id="fund-date" label="Date" type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
            </div>
            <Input id="fund-note" label="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
            <Button type="submit" disabled={add.isPending} className="w-full">{add.isPending ? "Saving…" : "Add entry"}</Button>
          </form>
        </Can>
      </Card>
      <Card>
        <h2 className="mb-3 font-display text-lg text-forest">Entries</h2>
        {list.data && list.data.length === 0 && <EmptyState title="Nothing recorded yet" body="Add the cash and bank balances the farm started with so the balance sheet shows the right figures." />}
        {list.data && list.data.length > 0 && (
          <table className="w-full text-sm">
            <tbody>
              {list.data.map((e) => (
                <tr key={e.id} className="border-b border-hairline/60">
                  <td className="py-2 align-top">{formatDate(e.entry_date)}</td>
                  <td className="py-2">
                    {FUNDING_LABELS[e.entry_type] ?? e.entry_type}
                    <span className="block text-xs text-muted">
                      {e.entry_type === "transfer" ? `${accountName(e.payment_account)} → ${accountName(e.to_account)}` : accountName(e.payment_account)}
                      {e.note ? ` · ${e.note}` : ""}
                    </span>
                  </td>
                  <td className={clsx("py-2 align-top", money, (e.entry_type === "drawing" || e.entry_type === "loan_repayment") && "text-clay")}>
                    {e.entry_type === "drawing" || e.entry_type === "loan_repayment" ? "−" : ""}{fmt(e.amount)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}

/** Balance of each account, and the payments that still need an account chosen (none is ever guessed). */
export function CashAccountsView({ asOf, onAsOf }: { asOf: string; onAsOf: (v: string) => void }) {
  const qc = useQueryClient();
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [target, setTarget] = useState<PaymentAccount | "">("");
  const [error, setError] = useState<string | null>(null);
  const summary = useQuery<CashAccountsSummary>({
    queryKey: ["finance-cash-accounts", asOf],
    queryFn: () => apiFetch<CashAccountsSummary>(`/api/v1/finance/cash-accounts?as_of=${asOf}`),
    enabled: !!asOf,
  });
  const waiting = useQuery<UnclassifiedPayments>({
    queryKey: ["finance-unclassified", asOf],
    queryFn: () => apiFetch<UnclassifiedPayments>(`/api/v1/finance/cash-accounts/unclassified?as_of=${asOf}`),
    enabled: !!asOf,
  });
  const assign = useMutation({
    mutationFn: () => apiFetch("/api/v1/finance/cash-accounts/assign", { method: "POST", body: JSON.stringify({ source_ids: [...picked], payment_account: target }) }),
    onSuccess: () => {
      setPicked(new Set()); setTarget(""); setError(null);
      REFRESH_AFTER_CASH_CHANGE.forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
    },
    onError: (e) => setError(errMsg(e, "Could not assign those payments")),
  });
  const items = waiting.data?.items ?? [];
  const allPicked = items.length > 0 && items.every((i) => picked.has(i.source_id));
  const toggle = (id: string) => setPicked((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  return (
    <div className="space-y-4">
      <Input id="ca-asof" label="As at" type="date" value={asOf} onChange={(e) => onAsOf(e.target.value)} />
      {summary.error && <ErrorState message={errMsg(summary.error, "Failed to load accounts")} />}
      {summary.data && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-4">
          {summary.data.accounts.map((a) => <StatCard key={a.code} label={`${a.name} (KES)`} value={fmt(a.balance)} />)}
          <StatCard label="Total cash and bank (KES)" value={fmt(summary.data.total)} />
        </div>
      )}
      {waiting.data && waiting.data.total > 0 && (
        <Card>
          <h2 className="mb-1 font-display text-lg text-forest">{waiting.data.total} payment{waiting.data.total === 1 ? "" : "s"} need an account</h2>
          <p className="mb-3 text-xs text-muted">
            These did not say whether the money went through cash, bank or M-Pesa, so they are held apart instead of guessed. Pick the ones that share an
            account and assign them; you can change your mind later. New transactions ask for the account when you record them.
          </p>
          {error && <ErrorState message={error} />}
          <div className="max-h-96 overflow-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-hairline text-left text-xs uppercase tracking-wider text-muted">
                  <th className={th}>
                    <input type="checkbox" aria-label="Select all shown" checked={allPicked}
                      onChange={() => setPicked(allPicked ? new Set() : new Set(items.map((i) => i.source_id)))} />
                  </th>
                  <th className={th}>Date</th><th className={th}>What</th><th className={clsx(th, "text-right")}>Amount</th>
                </tr>
              </thead>
              <tbody>
                {items.map((i) => (
                  <tr key={i.source_id} className="border-b border-hairline/60">
                    <td className="py-2"><input type="checkbox" aria-label={`Select ${i.memo}`} checked={picked.has(i.source_id)} onChange={() => toggle(i.source_id)} /></td>
                    <td className="py-2">{formatDate(i.date)}</td>
                    <td className="py-2">{i.memo}{i.kind ? <span className="text-muted"> · {i.kind}</span> : null}</td>
                    <td className={clsx("py-2", money, Number(i.amount) < 0 && "text-clay")}>{fmt(i.amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {waiting.data.shown < waiting.data.total && <p className="mt-2 text-xs text-muted">Showing the newest {waiting.data.shown} of {waiting.data.total}. Assign these, then the next ones appear.</p>}
          <Can permission="finance.create">
            <div className="mt-3 flex flex-wrap items-end gap-3">
              <Select id="ca-target" label={`Assign ${picked.size} selected to`} value={target} onChange={(e) => setTarget(e.target.value as PaymentAccount | "")}>
                <option value="">Choose…</option>
                {PAYMENT_ACCOUNT_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </Select>
              <Button disabled={picked.size === 0 || !target || assign.isPending} onClick={() => assign.mutate()}>{assign.isPending ? "Saving…" : "Assign"}</Button>
            </div>
          </Can>
        </Card>
      )}
      {waiting.data && waiting.data.total === 0 && <p className="text-sm text-muted">Every payment has an account.</p>}
    </div>
  );
}

// ------------------------------------------------------------------------------------------ fixed assets
/** Say that part of an existing expense (a purchase order, a hand-entered Equipment expense) paid for this asset. */
function LinkExpenseModal({ asset, onClose }: { asset: AssetNotInBooks | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [every, setEvery] = useState(false);
  const [chosen, setChosen] = useState("");
  const [amount, setAmount] = useState("");
  const [error, setError] = useState<string | null>(null);
  const list = useQuery<ExpenseCandidate[]>({
    queryKey: ["finance-asset-candidates", every],
    queryFn: () => apiFetch<ExpenseCandidate[]>(`/api/v1/finance/fixed-assets/expense-candidates?every_category=${every}`),
    enabled: !!asset,
  });
  const link = useMutation({
    mutationFn: () => apiFetch("/api/v1/finance/fixed-assets/links", {
      method: "POST", body: JSON.stringify({ finance_transaction_id: chosen, asset_id: asset?.asset_id, amount }),
    }),
    onSuccess: () => {
      ["finance-fixed-assets", "finance-asset-candidates", "finance-balance-sheet", "finance-income-statement", "finance-trial-balance", "finance-cash-flow", "finance-summary"]
        .forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
      setChosen(""); setAmount(""); setError(null); onClose();
    },
    onError: (e) => setError(errMsg(e, "Could not link that expense")),
  });
  if (!asset) return null;
  const pick = (id: string) => {
    setChosen(id);
    const c = list.data?.find((x) => x.finance_transaction_id === id);
    setAmount(c ? String(Math.min(Number(c.remaining), Number(asset.acquisition_cost))) : "");
  };
  return (
    <Modal open={!!asset} onClose={onClose} title={`Link an expense to ${asset.asset_number}`}>
      <div className="space-y-3 text-sm">
        {error && <ErrorState message={error} />}
        <p>
          <span className="font-medium">{asset.name}</span> cost {fmt(asset.acquisition_cost)}. Choose the expense that paid for it (for example the purchase order).
          That amount then counts as an investment in the Formal accounts, not an expense. The expense itself is not changed.
        </p>
        <Select id="le-expense" label="Expense" value={chosen} onChange={(e) => pick(e.target.value)}>
          <option value="">Choose…</option>
          {(list.data ?? []).map((c) => (
            <option key={c.finance_transaction_id} value={c.finance_transaction_id}>
              {formatDate(c.transaction_date)} · {c.description ?? c.category} · {fmt(c.remaining)} left
            </option>
          ))}
        </Select>
        {list.data && list.data.length === 0 && <p className="text-muted">No expenses are waiting to be linked{every ? "" : " under Equipment"}.</p>}
        <label className="flex items-center gap-2 text-xs text-muted">
          <input type="checkbox" checked={every} onChange={(e) => { setEvery(e.target.checked); setChosen(""); }} /> Show expenses in every category
        </label>
        <Input id="le-amount" label="Amount that paid for this asset (KES)" type="number" min="0" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} />
        <Button disabled={!chosen || !amount || link.isPending} className="w-full" onClick={() => link.mutate()}>{link.isPending ? "Saving…" : "Link expense"}</Button>
      </div>
    </Modal>
  );
}

/** Assets kept for years: cost, depreciation, what they are worth on the books, and the ones not in the books yet. */
export function FixedAssetsView({ asOf, onAsOf }: { asOf: string; onAsOf: (v: string) => void }) {
  const qc = useQueryClient();
  const [linking, setLinking] = useState<AssetNotInBooks | null>(null);
  const [error, setError] = useState<string | null>(null);
  const q = useQuery<FixedAssetsRegister>({
    queryKey: ["finance-fixed-assets", asOf],
    queryFn: () => apiFetch<FixedAssetsRegister>(`/api/v1/finance/fixed-assets?as_of=${asOf}`),
    enabled: !!asOf,
  });
  const record = useMutation({
    mutationFn: (id: string) => apiFetch(`/api/v1/assets/${id}/record-purchase`, { method: "POST" }),
    onSuccess: () => {
      setError(null);
      ["finance-fixed-assets", "finance-balance-sheet", "finance-income-statement", "finance-trial-balance", "finance-cash-flow", "finance-summary", "finance-transactions"]
        .forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
    },
    onError: (e) => setError(errMsg(e, "Could not record the purchase")),
  });
  const d = q.data;
  return (
    <div className="space-y-4">
      <Input id="fa-asof" label="As at" type="date" value={asOf} onChange={(e) => onAsOf(e.target.value)} />
      <p className="max-w-3xl text-sm text-muted">
        Assets you keep for years are <em>investments</em>: buying one is not an expense. Its cost is spread over its useful life as depreciation, booked at each
        month end, and when it is sold the books show a gain or a loss. Land and anything with no useful life is never depreciated.
      </p>
      {q.error && <ErrorState message={errMsg(q.error, "Failed to load fixed assets")} />}
      {d && (
        <>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            <StatCard label="Cost (KES)" value={fmt(d.total_cost)} />
            <StatCard label="Accumulated depreciation (KES)" value={fmt(d.total_accumulated_depreciation)} />
            <StatCard label="Net book value (KES)" value={fmt(d.total_net_book_value)} />
          </div>
          <Card>
            {d.assets.length === 0 ? (
              <EmptyState title="No assets in the books yet" body="An asset is in the books once its purchase is recorded in Finance, or an expense is linked to it." />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-hairline text-left text-xs uppercase tracking-wider text-muted">
                      <th className={th}>Asset</th><th className={th}>Acquired</th><th className={clsx(th, "text-right")}>Cost</th>
                      <th className={clsx(th, "text-right")}>Depreciation</th><th className={clsx(th, "text-right")}>Net book value</th><th className={th}>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.assets.map((a) => (
                      <tr key={a.asset_id} className="border-b border-hairline/60">
                        <td className="py-2">{a.asset_number} · {a.name}{!a.depreciated && <span className="text-xs text-muted"> (not depreciated)</span>}</td>
                        <td className="py-2">{formatDate(a.acquisition_date)}</td>
                        <td className={clsx("py-2", money)}>{fmt(a.cost)}</td><td className={clsx("py-2", money)}>{fmt(a.accumulated_depreciation)}</td>
                        <td className={clsx("py-2 font-medium", money)}>{fmt(a.net_book_value)}</td>
                        <td className="py-2 text-muted">{a.status === "disposed" ? `Disposed${a.disposed_on ? ` ${formatDate(a.disposed_on)}` : ""}` : a.status.replace(/_/g, " ")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <p className="mt-3 text-xs text-muted">Depreciation is booked at each month end, so the Assets page (which counts to today) can be a few days ahead of these figures.</p>
          </Card>
          {d.not_in_books.length > 0 && (
            <Card>
              <h2 className="mb-1 font-display text-lg text-forest">{d.not_in_books.length} asset{d.not_in_books.length === 1 ? "" : "s"} not in the books</h2>
              <p className="mb-3 text-xs text-muted">
                These have a cost but no purchase recorded in Finance, so they are missing here. If the cost was <em>not</em> yet entered anywhere, record the purchase.
                If it was already entered as an expense (for example through a purchase order), link that expense instead, so it is not counted twice.
              </p>
              {error && <ErrorState message={error} />}
              <table className="w-full text-sm">
                <tbody>
                  {d.not_in_books.map((a) => (
                    <tr key={a.asset_id} className="border-b border-hairline/60">
                      <td className="py-2">
                        {a.asset_number} · {a.name}
                        {a.status === "disposed" && a.disposal_proceeds && (
                          <span className="block text-xs text-clay">Sold for {fmt(a.disposal_proceeds)}, which counts fully as income because its cost was never in the books.</span>
                        )}
                      </td>
                      <td className={clsx("py-2", money)}>{fmt(a.acquisition_cost)}</td>
                      <td className="py-2 text-right">
                        <Can permission="assets.manage">
                          <Button variant="ghost" disabled={record.isPending} onClick={() => record.mutate(a.asset_id)}>Record purchase</Button>
                        </Can>{" "}
                        <Can permission="finance.create"><Button variant="ghost" onClick={() => setLinking(a)}>Link an expense</Button></Can>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          )}
        </>
      )}
      <LinkExpenseModal asset={linking} onClose={() => setLinking(null)} />
    </div>
  );
}

// ------------------------------------------------------------------------------------- estimated stock costs
/** Confirm an estimated stock cost, or correct it when the real invoice arrives (adds an adjusting entry; nothing is edited). */
export function ReviewCostModal({ item, onClose }: { item: EstimatedCostItem | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [cost, setCost] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const review = useMutation({
    mutationFn: (body: { unit_cost?: string; reason?: string }) =>
      apiFetch(`/api/v1/finance/stock-costs/${item?.movement_id}/review`, { method: "POST", body: JSON.stringify(body) }),
    onSuccess: () => {
      ["finance-transactions", "finance-summary", "finance-estimated", "finance-income-statement", "finance-cash-flow"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
      setCost(""); setReason(""); setError(null); onClose();
    },
    onError: (e) => setError(errMsg(e, "Could not save the review")),
  });
  if (!item) return null;
  const differs = cost !== "" && Number(cost) !== Number(item.unit_cost);
  const delta = differs ? (Number(cost) - Number(item.unit_cost)) * Number(item.quantity) : 0;
  return (
    <Modal open={!!item} onClose={onClose} title="Review estimated cost">
      <div className="space-y-3 text-sm">
        {error && <ErrorState message={error} />}
        <p>
          <span className="font-medium">{item.item_name}</span> · {item.movement_type} of {Number(item.quantity)} {item.unit} on {formatDate(item.transaction_date)}.
          No cost was entered, so it was estimated at <span className="font-medium">{fmt(item.unit_cost)}</span> per {item.unit} from your oldest purchases
          (total {fmt(item.amount)}).
        </p>
        <Input id="rc-cost" label={`Actual cost per ${item.unit} (leave empty to confirm the estimate)`} type="number" min="0" step="0.01" value={cost} onChange={(e) => setCost(e.target.value)} />
        {differs && <p className="text-muted">An adjusting entry of <span className="font-medium">{fmt(delta)}</span> will be added to expenses. The original entry stays as it is.</p>}
        <Input id="rc-reason" label="Reason or invoice number (optional)" value={reason} onChange={(e) => setReason(e.target.value)} />
        <Button disabled={review.isPending} className="w-full"
          onClick={() => review.mutate({ ...(cost !== "" ? { unit_cost: cost } : {}), ...(reason ? { reason } : {}) })}>
          {review.isPending ? "Saving…" : differs ? "Save corrected cost" : "Confirm estimate"}
        </Button>
      </div>
    </Modal>
  );
}
