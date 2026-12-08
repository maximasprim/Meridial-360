"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { AdminShell } from "@/components/admin-shell";
import { EmployeeAvatar } from "@/components/employees/employee-avatar";
import { Button, Input, Select, Modal, ErrorState, EmptyState, StatusBadge } from "@/components/ui";
import { apiFetch, ApiError } from "@/lib/api";
import { LoginAccountSelect } from "@/components/login-account-select";
import { useLoginAccounts, LOGIN_ACCOUNTS_KEY, type LoginAccount } from "@/lib/use-login-accounts";
import type { Employee } from "@/lib/types";

const EMPLOYMENT_TYPES = ["full_time", "part_time", "casual", "contract"] as const;
const STATUS_FILTERS = ["all", "active", "on_leave", "suspended", "terminated"] as const;

interface NewEmployeeBody {
  full_name: string; job_title?: string; department?: string; employment_type: string; hire_date?: string; user_id?: string;
  phone?: string; email?: string; national_id_number?: string; date_of_birth?: string; gender?: string;
}

export default function EmployeesPage() {
  const queryClient = useQueryClient();
  const [modalOpen, setModalOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("all");

  const { data, isLoading, error: loadError } = useQuery<Employee[]>({
    queryKey: ["employees"],
    queryFn: () => apiFetch<Employee[]>("/api/v1/employees"),
  });

  const accountsQuery = useLoginAccounts();
  const accounts = accountsQuery.data ?? [];
  const accountById = new Map(accounts.map((a) => [a.id, a]));

  const create = useMutation({
    mutationFn: (body: NewEmployeeBody) =>
      apiFetch("/api/v1/employees", { method: "POST", body: JSON.stringify(body) }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["employees"] });
      queryClient.invalidateQueries({ queryKey: LOGIN_ACCOUNTS_KEY });
      setModalOpen(false);
      setError(null);
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Failed to create employee"),
  });

  const rows = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (data ?? []).filter((e) =>
      (statusFilter === "all" || e.employment_status === statusFilter) &&
      (!q || [e.full_name, e.employee_number, e.phone, e.email, e.job_title, e.department].some((v) => (v ?? "").toLowerCase().includes(q))));
  }, [data, search, statusFilter]);

  return (
    <AdminShell>
      <div className="mb-6 flex items-center justify-between">
        <div>
          <h1 className="font-display text-2xl text-forest">Employees</h1>
          <p className="text-sm text-muted">Farm staff - bio-data, next of kin, documents, employment status and work shifts.</p>
        </div>
        <Button onClick={() => { setError(null); setModalOpen(true); }}>+ New employee</Button>
      </div>

      {loadError && <ErrorState message={loadError instanceof ApiError ? loadError.message : "Failed to load employees"} />}
      {isLoading && <p className="text-sm text-muted">Loading…</p>}
      {data && data.length === 0 && (
        <EmptyState title="No employees yet" body="Add farm staff to track roles and employment status." />
      )}

      {data && data.length > 0 && (
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <div className="w-full sm:w-72">
            <Input id="emp-search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search name, number, phone, title…" aria-label="Search employees" />
          </div>
          <div className="flex flex-wrap gap-2" role="tablist" aria-label="Filter by status">
            {STATUS_FILTERS.map((s) => (
              <button key={s} type="button" role="tab" aria-selected={statusFilter === s} onClick={() => setStatusFilter(s)}
                className={`rounded-full border px-3 py-1 text-xs capitalize transition-colors ${statusFilter === s ? "border-forest bg-forest text-paper" : "border-hairline bg-white/60 text-ink hover:bg-hairline/40"}`}>
                {s.replace(/_/g, " ")}
              </button>
            ))}
          </div>
          <span className="ml-auto text-xs text-muted">{rows.length} of {data.length}</span>
        </div>
      )}

      {data && data.length > 0 && rows.length === 0 && <EmptyState title="Nobody matches" body="Try another status or clear the search." />}

      {data && rows.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-hairline">
          <table className="w-full text-left text-sm">
            <thead className="bg-forest text-paper">
              <tr>
                <th className="px-4 py-3 font-medium">Employee #</th>
                <th className="px-4 py-3 font-medium">Name</th>
                <th className="px-4 py-3 font-medium">Phone</th>
                <th className="px-4 py-3 font-medium">Job title</th>
                <th className="px-4 py-3 font-medium">Department</th>
                <th className="px-4 py-3 font-medium">Login account</th>
                <th className="px-4 py-3 font-medium">Status</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((e, i) => (
                <tr key={e.id} className={i % 2 === 0 ? "bg-white/40" : "bg-white/70"}>
                  <td className="px-4 py-3">
                    <Link href={`/admin/employees/${e.id}`} className="font-mono text-xs text-forest hover:underline">
                      {e.employee_number}
                    </Link>
                  </td>
                  <td className="px-4 py-3 font-medium text-ink">
                    <span className="flex items-center gap-2"><EmployeeAvatar employeeId={e.id} name={e.full_name} hasPhoto={e.has_photo} version={e.photo_updated_at} size={28} />{e.full_name}</span>
                  </td>
                  <td className="px-4 py-3 text-muted">{e.phone ?? "-"}</td>
                  <td className="px-4 py-3 text-muted">{e.job_title ?? "-"}</td>
                  <td className="px-4 py-3 capitalize text-muted">{e.department ?? "-"}</td>
                  <td className="px-4 py-3 text-muted"><LoginCell account={e.user_id ? accountById.get(e.user_id) : undefined} linked={!!e.user_id} /></td>
                  <td className="px-4 py-3"><StatusBadge status={e.employment_status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title="New employee">
        <EmployeeForm error={error} pending={create.isPending} accounts={accounts} onSubmit={(b) => create.mutate(b)} />
      </Modal>
    </AdminShell>
  );
}

function LoginCell({ account, linked }: { account?: LoginAccount; linked: boolean }) {
  if (!linked) return <span>-</span>;
  if (!account) return <span className="text-xs">Linked</span>;
  return (
    <span className="text-xs">
      {account.email}
      {!account.is_active && <span className="ml-1 text-clay">(inactive)</span>}
    </span>
  );
}

function EmployeeForm({
  onSubmit,
  error,
  pending,
  accounts,
}: {
  onSubmit: (body: NewEmployeeBody) => void;
  error: string | null;
  pending: boolean;
  accounts: LoginAccount[];
}) {
  const [fullName, setFullName] = useState("");
  const [jobTitle, setJobTitle] = useState("");
  const [department, setDepartment] = useState("");
  const [employmentType, setEmploymentType] = useState<string>(EMPLOYMENT_TYPES[0]);
  const [hireDate, setHireDate] = useState("");
  const [userId, setUserId] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [nationalId, setNationalId] = useState("");
  const [dob, setDob] = useState("");
  const [gender, setGender] = useState("");

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit({
          full_name: fullName, job_title: jobTitle || undefined, department: department || undefined,
          employment_type: employmentType, hire_date: hireDate || undefined, user_id: userId || undefined,
          phone: phone || undefined, email: email || undefined, national_id_number: nationalId || undefined,
          date_of_birth: dob || undefined, gender: gender || undefined,
        });
      }}
      className="space-y-3"
    >
      {error && <ErrorState message={error} />}
      <Input id="emp-name" label="Full name" required value={fullName} onChange={(e) => setFullName(e.target.value)} />
      <div className="grid grid-cols-2 gap-3">
        <Input id="emp-phone" label="Phone" value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="07…" />
        <Input id="emp-email" label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
      </div>
      <div className="grid grid-cols-2 gap-3">
        <Input id="emp-natid" label="National ID number" value={nationalId} onChange={(e) => setNationalId(e.target.value)} />
        <Input id="emp-dob" label="Date of birth" type="date" value={dob} onChange={(e) => setDob(e.target.value)} />
      </div>
      <Select id="emp-gender" label="Gender" value={gender} onChange={(e) => setGender(e.target.value)}>
        <option value="">-</option>
        <option value="male">Male</option>
        <option value="female">Female</option>
        <option value="other">Other</option>
      </Select>
      <Input id="emp-title" label="Job title" value={jobTitle} onChange={(e) => setJobTitle(e.target.value)} placeholder="Herdsman, Milker…" />
      <Input id="emp-dept" label="Department" value={department} onChange={(e) => setDepartment(e.target.value)} placeholder="livestock, dairy…" />
      <Select id="emp-type" label="Employment type" value={employmentType} onChange={(e) => setEmploymentType(e.target.value)}>
        {EMPLOYMENT_TYPES.map((t) => (
          <option key={t} value={t}>{t.replace(/_/g, " ")}</option>
        ))}
      </Select>
      <Input id="emp-hire" label="Hire date" type="date" value={hireDate} onChange={(e) => setHireDate(e.target.value)} />
      <LoginAccountSelect
        id="emp-login"
        accounts={accounts}
        value={userId}
        onChange={(id) => {
          setUserId(id);
          const picked = accounts.find((a) => a.id === id);
          if (picked && !fullName.trim()) setFullName(picked.full_name);   // save retyping the name
        }}
      />
      <Button type="submit" disabled={pending} className="w-full">
        {pending ? "Creating…" : "Create employee"}
      </Button>
      <p className="text-xs text-muted">Next of kin, address, pay details and documents are added on the employee&apos;s page after saving.</p>
    </form>
  );
}
