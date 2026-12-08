// Shapes returned by /api/v1/leave, /api/v1/attendance and /api/v1/payroll.
export interface LeaveType { id: string; name: string; days_per_year: string | null; is_paid: boolean; applies_to: string; is_active: boolean; sort_order: number }
export interface LeaveRequest {
  id: string; employee_id: string; employee_name: string | null; employee_number: string | null; leave_type_id: string; leave_type_name: string | null;
  is_paid: boolean; start_date: string; end_date: string; days: string; status: string; reason: string | null; review_note: string | null;
  reviewed_at: string | null; created_at: string;
}
export interface BalanceLine { leave_type_id: string; leave_type_name: string; entitlement: string; adjustments: string; taken: string; pending: string; remaining: string }
export interface EmployeeBalances { employee_id: string; employee_name: string; employee_number: string; lines: BalanceLine[] }
export interface Holiday { id: string; holiday_date: string; name: string }

export interface AttendanceRecord { id: string; employee_id: string; work_date: string; status: string; clock_in: string | null; clock_out: string | null; notes: string | null; hours_worked: string | null }
export interface RosterRow {
  employee_id: string; employee_name: string; employee_number: string; job_title: string | null; department: string | null;
  shift_start: string | null; shift_end: string | null; on_leave: string | null; record: AttendanceRecord | null;
}
export interface Roster { work_date: string; is_rest_day: boolean; holiday_name: string | null; rows: RosterRow[] }
export interface AttendanceSummaryRow { employee_id: string; employee_name: string; employee_number: string; present: string; late: string; half_day: string; absent: string; leave_days: string; hours: string }

export interface PayeBand { up_to: string | number | null; rate: string | number }
export interface PayrollSettings {
  paye_bands: PayeBand[]; personal_relief: string | number; nssf_rate: string | number; nssf_upper_limit: string | number; shif_rate: string | number;
  shif_minimum: string | number; housing_levy_rate: string | number; housing_levy_employer_rate: string | number; nita_levy: string | number;
  unpaid_leave_divisor: number; updated_at: string | null; is_default: boolean;
}
export interface PayItem { id: string; employee_id: string; kind: string; label: string; amount: string; is_active: boolean; start_date: string | null; end_date: string | null }
export interface PayrollRun {
  id: string; period_year: number; period_month: number; status: string; notes: string | null; employee_count: number; total_gross: string; total_statutory: string;
  total_other_deductions: string; total_reimbursements: string; total_net: string; total_employer_contributions: string; total_employer_cost: string;
  approved_at: string | null; paid_at: string | null; created_at: string;
}
export interface PayslipSummary {
  id: string; employee_id: string; employee_number: string; employee_name: string; job_title: string | null; pay_frequency: string; days_paid: string | null;
  gross_pay: string; paye: string; nssf_employee: string; shif: string; housing_levy_employee: string; other_deductions: string; total_deductions: string;
  net_pay: string; employer_cost: string; warnings: string | null;
}
export interface PayslipLine { id: string; kind: string; label: string; amount: string; source: string }
export interface Payslip extends PayslipSummary {
  run_id: string; period_year: number | null; period_month: number | null; run_status: string | null; payment_method: string | null; payment_destination: string | null;
  basic_rate: string; unpaid_leave_days: string; basic_earned: string; other_earnings: string; reimbursements: string; nssf_employer: string;
  housing_levy_employer: string; nita_levy: string; taxable_pay: string; adjustments: PayslipLine[];
}
export interface PayrollRunDetail extends PayrollRun { payslips: PayslipSummary[]; skipped: { employee_id: string; employee_name: string; reason: string }[] }

export const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
export const money = (v: string | number | null | undefined) =>
  v === null || v === undefined || v === "" ? "-" : Number(v).toLocaleString("en-KE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const days = (v: string | number | null | undefined) => (v === null || v === undefined ? "-" : String(Number(v)));
