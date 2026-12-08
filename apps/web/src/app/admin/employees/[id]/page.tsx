"use client";

import { useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { AdminShell } from "@/components/admin-shell";
import { EditEntityModal } from "@/components/edit-entity-modal";
import { useCan } from "@/lib/use-auth";
import { Card, StatusBadge, ErrorState, Button, Input } from "@/components/ui";
import { apiFetch, ApiError } from "@/lib/api";
import { LoginAccountSelect } from "@/components/login-account-select";
import { useLoginAccounts, LOGIN_ACCOUNTS_KEY } from "@/lib/use-login-accounts";
import { ProfileSection, type FieldDef } from "@/components/employees/profile-section";
import { ContactsPanel } from "@/components/employees/contacts-panel";
import { PayItemsPanel } from "@/components/employees/pay-items-panel";
import { EmployeePhoto } from "@/components/employees/employee-avatar";
import { DocumentsPanel, daysUntil } from "@/components/employees/documents-panel";
import type { Employee, EmployeeDetail, WorkShift } from "@/lib/types";
import { formatDate, formatDateTime } from "@/lib/format";

const opt = (...values: string[]) => values.map((v) => ({ value: v, label: v.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()) }));
const kes = (v: unknown) => (v === null || v === undefined || v === "" ? null : `KES ${Number(v).toLocaleString()}`);

// What each block of the profile holds. `reports_to_id` gets its choices (the other employees) when the page renders.
const PERSONAL: FieldDef[] = [
  { name: "date_of_birth", label: "Date of birth", type: "date" },
  { name: "gender", label: "Gender", type: "select", options: opt("male", "female", "other") },
  { name: "marital_status", label: "Marital status", type: "select", options: opt("single", "married", "divorced", "widowed") },
  { name: "nationality", label: "Nationality", placeholder: "Kenyan" },
  { name: "blood_group", label: "Blood group", placeholder: "O+" },
  { name: "education_level", label: "Education level", placeholder: "KCSE, Diploma, Degree…" },
  { name: "skills", label: "Skills & experience", type: "textarea", wide: true },
];
const CONTACT: FieldDef[] = [
  { name: "phone", label: "Phone" },
  { name: "alternative_phone", label: "Alternative phone" },
  { name: "email", label: "Email" },
  { name: "county", label: "County" },
  { name: "residential_address", label: "Home address", wide: true },
  { name: "postal_address", label: "Postal address", wide: true },
];
const IDENTIFICATION: FieldDef[] = [
  { name: "national_id_number", label: "National ID number" },
  { name: "passport_number", label: "Passport number" },
  { name: "tax_pin", label: "Tax PIN (KRA)" },
  { name: "social_security_number", label: "Social security number (NSSF)" },
  { name: "health_insurance_number", label: "Health insurance number (SHA / NHIF)", wide: true },
];
const PAY: FieldDef[] = [
  { name: "basic_pay", label: "Basic pay (KES)", type: "number", display: (r) => kes(r.basic_pay) },
  { name: "pay_frequency", label: "Paid", type: "select", options: opt("daily", "weekly", "monthly") },
  { name: "payment_method", label: "Payment method", type: "select", options: [{ value: "cash", label: "Cash" }, { value: "bank", label: "Bank transfer" }, { value: "mobile_money", label: "Mobile money" }] },
  { name: "mobile_money_number", label: "Mobile money number" },
  { name: "bank_name", label: "Bank" },
  { name: "bank_branch", label: "Branch" },
  { name: "bank_account_name", label: "Account name" },
  { name: "bank_account_number", label: "Account number" },
  { name: "statutory_deductions", label: "NSSF, SHIF, housing levy and PAYE apply", type: "select", wide: true, options: [{ value: "true", label: "Yes" }, { value: "false", label: "No" }] },
];

const STATUS_TRANSITIONS: Record<string, string[]> = {
  active: ["on_leave", "suspended", "terminated"],
  on_leave: ["active", "terminated"],
  suspended: ["active", "terminated"],
  terminated: [],
};

export default function EmployeeDetailPage() {
  const { id } = useParams<{ id: string }>();
  const queryClient = useQueryClient();
  const [editOpen, setEditOpen] = useState(false);
  const can = useCan();
  const [statusError, setStatusError] = useState<string | null>(null);
  const [shiftDate, setShiftDate] = useState("");
  const [startTime, setStartTime] = useState("");
  const [endTime, setEndTime] = useState("");
  const [shiftError, setShiftError] = useState<string | null>(null);
  const [pickedAccount, setPickedAccount] = useState<string | null>(null);   // null = not touched yet
  const [accountError, setAccountError] = useState<string | null>(null);

  const employeeQuery = useQuery<EmployeeDetail>({
    queryKey: ["employee", id],
    queryFn: () => apiFetch<EmployeeDetail>(`/api/v1/employees/${id}`),
  });
  const shiftsQuery = useQuery<WorkShift[]>({
    queryKey: ["employee-shifts", id],
    queryFn: () => apiFetch<WorkShift[]>(`/api/v1/employees/${id}/shifts`),
  });

  const accountsQuery = useLoginAccounts(can("employees.manage"));
  const colleaguesQuery = useQuery<Employee[]>({
    queryKey: ["employees"],
    queryFn: () => apiFetch<Employee[]>("/api/v1/employees"),
  });

  const linkAccount = useMutation({
    mutationFn: (userId: string | null) =>
      apiFetch(`/api/v1/employees/${id}`, { method: "PATCH", body: JSON.stringify({ user_id: userId }) }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["employee", id] });
      queryClient.invalidateQueries({ queryKey: ["employees"] });
      queryClient.invalidateQueries({ queryKey: LOGIN_ACCOUNTS_KEY });
      setPickedAccount(null);
      setAccountError(null);
    },
    onError: (err) => setAccountError(err instanceof ApiError ? err.message : "Failed to update the login account"),
  });

  const changeStatus = useMutation({
    mutationFn: (status: string) =>
      apiFetch(`/api/v1/employees/${id}/status`, { method: "PATCH", body: JSON.stringify({ status }) }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["employee", id] });
      queryClient.invalidateQueries({ queryKey: ["employees"] });
      setStatusError(null);
    },
    onError: (err) => setStatusError(err instanceof ApiError ? err.message : "Failed to change status"),
  });

  const addShift = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/employees/${id}/shifts`, {
        method: "POST",
        body: JSON.stringify({
          shift_date: shiftDate,
          start_time: startTime || undefined,
          end_time: endTime || undefined,
        }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["employee-shifts", id] });
      setShiftDate("");
      setStartTime("");
      setEndTime("");
      setShiftError(null);
    },
    onError: (err) => setShiftError(err instanceof ApiError ? err.message : "Failed to add shift"),
  });

  if (employeeQuery.error) {
    return (
      <AdminShell>
        <ErrorState message={employeeQuery.error instanceof ApiError ? employeeQuery.error.message : "Failed to load employee"} />
      </AdminShell>
    );
  }
  if (!employeeQuery.data) {
    return (
      <AdminShell>
        <p className="text-sm text-muted">Loading…</p>
      </AdminShell>
    );
  }

  const employee = employeeQuery.data;
  const nextStatuses = STATUS_TRANSITIONS[employee.employment_status] ?? [];
  const accounts = accountsQuery.data ?? [];
  const linkedAccount = accounts.find((a) => a.id === employee.user_id);
  const selectedAccount = pickedAccount ?? employee.user_id ?? "";
  const canEdit = can("employees.manage");
  const record = employee as unknown as Record<string, unknown>;
  const employment: FieldDef[] = [
    { name: "job_title", label: "Job title" },
    { name: "department", label: "Department" },
    { name: "employment_type", label: "Employment type", type: "select", options: opt("full_time", "part_time", "casual", "contract") },
    { name: "hire_date", label: "Hire date", type: "date" },
    { name: "probation_end_date", label: "Probation ends", type: "date" },
    { name: "contract_end_date", label: "Contract ends", type: "date" },
    {
      name: "reports_to_id", label: "Reports to", type: "select", wide: true,
      options: (colleaguesQuery.data ?? []).filter((c) => c.id !== employee.id).map((c) => ({ value: c.id, label: `${c.full_name} (${c.employee_number})` })),
      display: (r) => (r.reports_to_name as string | null) ?? null,
    },
  ];
  const attention = (employee.documents ?? []).filter((d) => { const n = daysUntil(d.expiry_date); return n !== null && n <= 30; });
  const completeness = employee.profile_completeness ?? 0;
  const leftButStillActive =
    !!linkedAccount?.is_active && (employee.employment_status === "terminated" || employee.employment_status === "suspended");

  return (
    <AdminShell>
      <EditEntityModal entity="employees" id={id} record={employee} open={editOpen} onClose={() => setEditOpen(false)} invalidate={[["employee", id], ["employees"]]} />
      <div className="mb-6 flex items-start justify-between">
        <div className="flex items-start gap-5">
          <EmployeePhoto employeeId={employee.id} name={employee.full_name} hasPhoto={employee.has_photo} version={employee.photo_updated_at}
            canEdit={canEdit} onChanged={() => { queryClient.invalidateQueries({ queryKey: ["employee", id] }); queryClient.invalidateQueries({ queryKey: ["employees"] }); }} />
          <div>
          <div className="mb-2 flex items-center gap-3"><StatusBadge status={employee.employment_status} />{can("employees.manage") && <button type="button" onClick={() => setEditOpen(true)} className="rounded border border-hairline px-2 py-0.5 text-xs text-forest hover:bg-forest/5">Edit</button>}</div>
          <h1 className="font-display text-2xl text-forest">{employee.full_name}</h1>
          <p className="text-sm text-muted">
            {employee.employee_number} · {employee.job_title ?? "No title"} · {employee.department ?? "No department"}
          </p>
          </div>
        </div>
      </div>

      {nextStatuses.length > 0 && (
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <span className="text-xs uppercase tracking-wider text-muted">Change status:</span>
          {nextStatuses.map((next) => (
            <Button
              key={next}
              variant="ghost"
              className="px-3 py-1 text-xs capitalize"
              disabled={changeStatus.isPending}
              onClick={() => changeStatus.mutate(next)}
            >
              → {next.replace(/_/g, " ")}
            </Button>
          ))}
        </div>
      )}
      {statusError && <div className="mb-4"><ErrorState message={statusError} /></div>}

      {attention.length > 0 && (
        <div className="mb-4 rounded-md border border-clay/40 bg-clay/5 px-3 py-2 text-sm text-clay">
          {attention.length === 1 ? "A document needs attention" : `${attention.length} documents need attention`}:{" "}
          {attention.map((d) => d.title).join(", ")} - expired or expiring within 30 days. See Documents below.
        </div>
      )}

      <div className="mb-4 rounded-lg border border-hairline bg-white/60 px-4 py-3">
        <div className="flex items-center justify-between text-sm">
          <span className="font-medium text-ink">Profile {completeness}% complete</span>
          {completeness < 100 && (employee.profile_missing?.length ?? 0) > 0 && (
            <span className="text-xs text-muted">Still missing: {employee.profile_missing!.join(", ")}</span>
          )}
        </div>
        <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-hairline/60" role="progressbar" aria-valuenow={completeness} aria-valuemin={0} aria-valuemax={100} aria-label="Profile completeness">
          <div className="h-full rounded-full bg-forest transition-all" style={{ width: `${completeness}%` }} />
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <Card className="md:col-span-2">
          <h2 className="mb-3 font-display text-lg text-forest">Login account</h2>
          {employee.user_id ? (
            <p className="mb-3 text-sm text-ink">
              {linkedAccount ? (
                <>
                  Signs in as <span className="font-medium">{linkedAccount.email}</span>
                  {linkedAccount.is_active ? "" : " (account is inactive)"}
                </>
              ) : (
                "Linked to a login account."
              )}
              {can("users.manage") && (
                <>
                  {" "}
                  <Link href="/admin/users" className="text-forest hover:underline">Manage on the Team page</Link>
                </>
              )}
            </p>
          ) : (
            <p className="mb-3 text-sm text-muted">No login account. Link one so this person&apos;s employment and sign-in stay together.</p>
          )}
          {leftButStillActive && (
            <div className="mb-3 rounded-md border border-clay/40 bg-clay/5 px-3 py-2 text-sm text-clay">
              This person is {employee.employment_status}, but their login account is still active. Switch the account off
              on the Team page (Edit details) so they can no longer sign in.
            </div>
          )}
          {accountError && <div className="mb-2"><ErrorState message={accountError} /></div>}
          {can("employees.manage") && (
            <form
              onSubmit={(e) => { e.preventDefault(); linkAccount.mutate(selectedAccount || null); }}
              className="flex flex-col gap-2 sm:flex-row sm:items-end"
            >
              <div className="flex-1">
                <LoginAccountSelect
                  id="emp-detail-login"
                  label="Linked login account"
                  accounts={accounts}
                  value={selectedAccount}
                  currentEmployeeId={employee.id}
                  onChange={setPickedAccount}
                />
              </div>
              <Button type="submit" disabled={linkAccount.isPending || selectedAccount === (employee.user_id ?? "")} className="text-xs">
                {linkAccount.isPending ? "Saving…" : "Save"}
              </Button>
            </form>
          )}
        </Card>

        <ProfileSection title="Personal details" fields={PERSONAL} record={record} employeeId={employee.id} canEdit={canEdit} />
        <ProfileSection title="Contact & address" fields={CONTACT} record={record} employeeId={employee.id} canEdit={canEdit} />
        <ProfileSection title="Identification & statutory" hint="Numbers needed for tax, social security and health cover." fields={IDENTIFICATION} record={record} employeeId={employee.id} canEdit={canEdit} />
        <ProfileSection title="Employment details" fields={employment} record={record} employeeId={employee.id} canEdit={canEdit} />
        <ProfileSection title="Pay & payment details" hint="Used when payroll is run. Daily-rate staff are paid for the days recorded in Attendance." fields={PAY} record={record} employeeId={employee.id} canEdit={canEdit} />
        {can("payroll.manage") && <PayItemsPanel employeeId={employee.id} />}
        <ContactsPanel employeeId={employee.id} contacts={employee.contacts ?? []} canEdit={canEdit} />
        <DocumentsPanel employeeId={employee.id} documents={employee.documents ?? []} canEdit={canEdit} />

        <Card>
          <h2 className="mb-3 font-display text-lg text-forest">Status history</h2>
          {employee.status_history.length === 0 ? (
            <p className="text-sm text-muted">No status changes yet.</p>
          ) : (
            <ol className="relative space-y-4 border-l border-hairline pl-6">
              {employee.status_history.map((event, i) => (
                <li key={i} className="relative">
                  <span className="absolute -left-[27px] top-1 h-2.5 w-2.5 rounded-full bg-brass" />
                  <p className="text-sm font-medium capitalize text-ink">
                    {event.from_status ? `${event.from_status.replace(/_/g, " ")} → ` : ""}
                    {event.to_status.replace(/_/g, " ")}
                  </p>
                  <p className="text-xs text-muted">{formatDateTime(event.changed_at)}</p>
                  {event.reason && <p className="text-xs text-muted">{event.reason}</p>}
                </li>
              ))}
            </ol>
          )}
        </Card>

        <Card>
          <h2 className="mb-3 font-display text-lg text-forest">Work shifts</h2>
          {shiftError && <div className="mb-2"><ErrorState message={shiftError} /></div>}
          <form
            onSubmit={(e) => { e.preventDefault(); addShift.mutate(); }}
            className="mb-4 grid grid-cols-3 gap-2"
          >
            <Input type="date" required value={shiftDate} onChange={(e) => setShiftDate(e.target.value)} />
            <Input type="time" value={startTime} onChange={(e) => setStartTime(e.target.value)} />
            <Input type="time" value={endTime} onChange={(e) => setEndTime(e.target.value)} />
            <Button type="submit" disabled={addShift.isPending} className="col-span-3 text-xs">
              {addShift.isPending ? "Adding…" : "+ Add shift"}
            </Button>
          </form>
          {shiftsQuery.data && shiftsQuery.data.length === 0 && (
            <p className="text-sm text-muted">No shifts scheduled yet.</p>
          )}
          {shiftsQuery.data && shiftsQuery.data.length > 0 && (
            <ul className="space-y-2 text-sm">
              {shiftsQuery.data.map((s) => (
                <li key={s.id} className="flex justify-between border-b border-hairline/60 pb-2">
                  <span className="text-ink">{formatDate(s.shift_date)}</span>
                  <span className="text-muted">{s.start_time ?? "-"}{s.end_time ? ` – ${s.end_time}` : ""}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </AdminShell>
  );
}
