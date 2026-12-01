"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button, Card, ErrorState, Input, Modal, Select } from "@/components/ui";
import { PencilIcon, TrashIcon } from "@/components/row-icons";
import { apiFetch, ApiError } from "@/lib/api";
import type { EmployeeContact } from "@/lib/types";
import { formatDate } from "@/lib/format";

const TYPES = [
  { value: "next_of_kin", label: "Next of kin", plural: "Next of kin" },
  { value: "emergency_contact", label: "Emergency contact", plural: "Emergency contacts" },
  { value: "dependant", label: "Dependant", plural: "Dependants" },
] as const;

const EMPTY = { contact_type: "next_of_kin", full_name: "", relationship: "", phone: "", alternative_phone: "", email: "", address: "", national_id_number: "", date_of_birth: "", notes: "", is_primary: false };
type Draft = typeof EMPTY;

/** Next of kin, emergency contacts and dependants for one employee: add, edit and remove. */
export function ContactsPanel({ employeeId, contacts, canEdit }: { employeeId: string; contacts: EmployeeContact[]; canEdit: boolean }) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<EmployeeContact | null>(null);
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [error, setError] = useState<string | null>(null);

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["employee", employeeId] });
    queryClient.invalidateQueries({ queryKey: ["employees"] });
  };
  const text = (s: string) => (s.trim() === "" ? null : s.trim());

  const save = useMutation({
    mutationFn: () => {
      const body = {
        contact_type: draft.contact_type, full_name: draft.full_name.trim(), relationship: text(draft.relationship), phone: text(draft.phone),
        alternative_phone: text(draft.alternative_phone), email: text(draft.email), address: text(draft.address),
        national_id_number: text(draft.national_id_number), date_of_birth: text(draft.date_of_birth), notes: text(draft.notes),
        ...(draft.is_primary ? { is_primary: true } : {}),
      };
      return editing
        ? apiFetch(`/api/v1/employees/${employeeId}/contacts/${editing.id}`, { method: "PATCH", body: JSON.stringify(body) })
        : apiFetch(`/api/v1/employees/${employeeId}/contacts`, { method: "POST", body: JSON.stringify(body) });
    },
    onSuccess: () => { setOpen(false); setError(null); refresh(); },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not save the contact"),
  });
  const remove = useMutation({
    mutationFn: (id: string) => apiFetch(`/api/v1/employees/${employeeId}/contacts/${id}`, { method: "DELETE" }),
    onSuccess: refresh,
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not remove the contact"),
  });

  const openNew = (type: string) => { setEditing(null); setDraft({ ...EMPTY, contact_type: type }); setError(null); setOpen(true); };
  const openEdit = (c: EmployeeContact) => {
    setEditing(c);
    setDraft({
      contact_type: c.contact_type, full_name: c.full_name, relationship: c.relationship ?? "", phone: c.phone ?? "", alternative_phone: c.alternative_phone ?? "",
      email: c.email ?? "", address: c.address ?? "", national_id_number: c.national_id_number ?? "", date_of_birth: c.date_of_birth ?? "", notes: c.notes ?? "", is_primary: c.is_primary,
    });
    setError(null);
    setOpen(true);
  };
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => setDraft((d) => ({ ...d, [key]: value }));
  const needsPhone = draft.contact_type !== "dependant";

  return (
    <Card className="md:col-span-2">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="font-display text-lg text-forest">Next of kin & contacts</h2>
        {canEdit && <Button variant="ghost" className="px-3 py-1 text-xs" onClick={() => openNew("next_of_kin")}>+ Add</Button>}
      </div>
      {error && !open && <div className="mb-2"><ErrorState message={error} /></div>}

      <div className="space-y-5">
        {TYPES.map((t) => {
          const rows = contacts.filter((c) => c.contact_type === t.value);
          return (
            <div key={t.value}>
              <h3 className="mb-2 text-xs font-medium uppercase tracking-wider text-muted">{t.plural} · {rows.length}</h3>
              {rows.length === 0 ? (
                <p className="text-sm text-muted">
                  None recorded.{canEdit && <> <button type="button" className="text-forest underline" onClick={() => openNew(t.value)}>Add one</button></>}
                </p>
              ) : (
                <ul className="divide-y divide-hairline/60">
                  {rows.map((c) => (
                    <li key={c.id} className="flex items-start justify-between gap-3 py-2 text-sm">
                      <div>
                        <p className="font-medium text-ink">
                          {c.full_name}
                          {c.relationship && <span className="font-normal text-muted"> · {c.relationship}</span>}
                          {c.is_primary && <span className="ml-2 rounded-full bg-forest/10 px-2 py-0.5 text-xs font-normal text-forest">Primary</span>}
                        </p>
                        <p className="text-xs text-muted">
                          {[c.phone, c.alternative_phone, c.email].filter(Boolean).join(" · ") || "No phone recorded"}
                          {c.date_of_birth ? ` · born ${formatDate(c.date_of_birth)}` : ""}
                        </p>
                        {c.address && <p className="text-xs text-muted">{c.address}</p>}
                        {c.notes && <p className="text-xs text-muted">{c.notes}</p>}
                      </div>
                      {canEdit && (
                        <span className="inline-flex shrink-0 items-center gap-1">
                          <button type="button" title="Edit" aria-label={`Edit ${c.full_name}`} onClick={() => openEdit(c)}
                            className="rounded p-1 text-muted transition-colors hover:bg-hairline/50 hover:text-forest"><PencilIcon /></button>
                          <button type="button" title="Remove" aria-label={`Remove ${c.full_name}`} disabled={remove.isPending}
                            onClick={() => { if (window.confirm(`Remove ${c.full_name}?`)) remove.mutate(c.id); }}
                            className="rounded p-1 text-muted transition-colors hover:bg-clay/10 hover:text-clay disabled:opacity-50"><TrashIcon /></button>
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          );
        })}
      </div>

      <Modal open={open} onClose={() => setOpen(false)} title={editing ? "Edit contact" : "Add a contact"}>
        <form onSubmit={(e) => { e.preventDefault(); setError(null); save.mutate(); }} className="space-y-3">
          {error && <ErrorState message={error} />}
          <Select id="contact-type" label="Type" value={draft.contact_type} onChange={(e) => set("contact_type", e.target.value)}>
            {TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
          </Select>
          <Input id="contact-name" label="Full name" required value={draft.full_name} onChange={(e) => set("full_name", e.target.value)} />
          <div className="grid grid-cols-2 gap-3">
            <Input id="contact-rel" label="Relationship" placeholder="spouse, parent, brother…" value={draft.relationship} onChange={(e) => set("relationship", e.target.value)} />
            <Input id="contact-phone" label={needsPhone ? "Phone" : "Phone (optional)"} required={needsPhone} value={draft.phone} onChange={(e) => set("phone", e.target.value)} />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Input id="contact-phone2" label="Alternative phone" value={draft.alternative_phone} onChange={(e) => set("alternative_phone", e.target.value)} />
            <Input id="contact-email" label="Email" type="email" value={draft.email} onChange={(e) => set("email", e.target.value)} />
          </div>
          <Input id="contact-address" label="Address" value={draft.address} onChange={(e) => set("address", e.target.value)} />
          <div className="grid grid-cols-2 gap-3">
            <Input id="contact-id" label="ID number" value={draft.national_id_number} onChange={(e) => set("national_id_number", e.target.value)} />
            <Input id="contact-dob" label="Date of birth" type="date" value={draft.date_of_birth} onChange={(e) => set("date_of_birth", e.target.value)} />
          </div>
          <Input id="contact-notes" label="Notes" maxLength={255} value={draft.notes} onChange={(e) => set("notes", e.target.value)} />
          <label className="flex items-center gap-2 text-sm text-ink">
            <input type="checkbox" checked={draft.is_primary} disabled={!!editing?.is_primary} onChange={(e) => set("is_primary", e.target.checked)} />
            The main {TYPES.find((t) => t.value === draft.contact_type)?.label.toLowerCase()}
          </label>
          <Button type="submit" disabled={save.isPending} className="w-full">{save.isPending ? "Saving…" : editing ? "Save changes" : "Add contact"}</Button>
        </form>
      </Modal>
    </Card>
  );
}
