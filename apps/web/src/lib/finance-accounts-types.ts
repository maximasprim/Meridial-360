// Types for the formal-accounts, cash-flow and estimated-cost endpoints (api: /api/v1/finance/...).
// Money arrives from the API as decimal strings ("4000.00"); format with Number().

export type FinanceBasis = "management" | "formal";

export interface AccountInfo { code: string; name: string; kind: string; normal: string }

export interface TrialBalanceRow { code: string; name: string; kind: string; debit: string; credit: string; balance: string }
export interface TrialBalance { as_of: string; rows: TrialBalanceRow[]; total_debit: string; total_credit: string; balanced: boolean }

export interface StatementRow { code: string; name: string; amount: string }
export interface ReconciliationItem { label: string; amount: string }
export interface IncomeStatement {
  start_date: string; end_date: string;
  revenue: StatementRow[]; expenses: StatementRow[];
  total_revenue: string; total_expense: string; net_profit: string;
  reconciliation: { management_net: string; items: ReconciliationItem[]; formal_net: string; unexplained: string };
}

export interface BalanceSheet {
  as_of: string;
  assets: StatementRow[]; liabilities: StatementRow[]; equity: StatementRow[];
  total_cash_and_bank?: string;
  total_assets: string; total_liabilities: string; total_equity: string; total_liabilities_and_equity: string;
  balanced: boolean; difference: string;
  inventory_check?: { ledger_value: string; stock_valuation_today: string; difference: string; comparable: boolean };
}

export interface LedgerRow { date: string; memo: string; source_type: string; debit: string; credit: string; balance: string }
export interface GeneralLedger {
  code: string; name: string; normal: string; start_date: string; end_date: string;
  opening_balance: string; closing_balance: string; rows: LedgerRow[];
}

export interface CashFlowRow { bucket: string; label: string; amount: string }
export interface CashFlowAccount {
  code: string; name: string; opening: string; money_in: string; money_out: string; transfers_in: string; transfers_out: string; closing: string;
}
export interface CashFlow {
  start_date: string; end_date: string; opening_cash: string; closing_cash: string; net_change: string;
  accounts: CashFlowAccount[];
  cash_in: CashFlowRow[]; cash_out: CashFlowRow[]; total_cash_in: string; total_cash_out: string; operating_net: string;
  owner_in: CashFlowRow[]; owner_out: CashFlowRow[]; owner_net: string;
}

export type PaymentAccount = "cash" | "bank" | "mobile_money";
export const PAYMENT_ACCOUNT_LABELS: Record<PaymentAccount, string> = { cash: "Cash on hand", bank: "Bank", mobile_money: "M-Pesa and mobile money" };

export interface EquityEntry {
  id: string; entry_type: string; amount: string; entry_date: string; note: string | null; created_at: string;
  payment_account: PaymentAccount | null; to_account: PaymentAccount | null;
}

export interface CashAccountBalance { code: string; name: string; balance: string }
export interface CashAccountsSummary { as_of: string; accounts: CashAccountBalance[]; total: string; unclassified: { count: number; net: string } }
export interface UnclassifiedPayment { source_id: string; date: string; memo: string; source_type: string; kind: string; amount: string }
export interface UnclassifiedPayments { total: number; shown: number; net: string; items: UnclassifiedPayment[] }

export interface EstimatedCostItem {
  movement_id: string; finance_transaction_id: string; item_name: string; movement_type: string;
  quantity: string; unit: string; unit_cost: string; amount: string; category: string; transaction_date: string; reviewed: boolean;
}
export interface EstimatedCosts { pending_count: number; pending_amount: string; items: EstimatedCostItem[] }
