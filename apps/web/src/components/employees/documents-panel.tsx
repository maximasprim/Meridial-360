"use client";

import { useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button, Card, ErrorState, Input, Modal, Select } from "@/components/ui";
import { PencilIcon, TrashIcon } from "@/components/row-icons";
import { apiDownload, apiFetch, apiUpload, ApiError } from "@/lib/api";
import type { EmployeeDocument } from "@/lib/types";
import { formatDate } from "@/lib/format";

export const DOCUMENT_TYPES = [
  { value: "national_id", label: "National ID" }, { value: "passport", label: "Passport" }, { value: "contract", label: "Employment contract" },
  { value: "cv", label: "CV" }, { value: "certificate", label: "Certificate / qualification" }, { value: "driving_licence", label: "Driving licence" },
  { value: "work_permit", label: "Work permit" }, { value: "medical", label: "Medical / fitness" }, { value: "tax", label: "Tax document" }, { value: "other", label: "Other" },
];
const typeLabel = (v: string) => DOCUMENT_TYPES.find((t) => t.value === v)?.label ?? v;

/** Days from today until a date (negative when it has passed), or null when there is no date. */
export function daysUntil(date: string | null): number | null {
  if (!date) return null;
  const today = new Date(); today.setHours(0, 0, 0, 0);
  return Math.round((new Date(`${date}T00:00:00`).getTime() - today.getTime()) / 86_400_000);
}

const fileSize = (n: number | null | undefined) => (n == null ? "" : n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);

const EMPTY = { document_type: "other", title: "", document_number: "", issue_date: "", expiry_date: "", notes: "" };
type Draft = typeof EMPTY;

/** The register of an employee's documents and when each one expires. */
export function DocumentsPanel({ employeeId, documents, canEdit }: { employeeId: string; documents: EmployeeDocument[]; canEdit: boolean }) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<EmployeeDocument | null>(null);
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [error, setError] = useState<string | null>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["employee", employeeId] });
  // The scanned file behind a document: a single hidden file box is shared by every row.
  const picker = useRef<HTMLInputElement>(null);
  const [target, setTarget] = useState<string | null>(null);
  const [busyFile, setBusyFile] = useState<string | null>(null);
  const fileUrl = (id: string) => `/api/v1/employees/${employeeId}/documents/${id}/file`;
  const choose = (id: string) => { setTarget(id); picker.current?.click(); };
  const attach = async (file: File) => {
    if (!target) return;
    setBusyFile(target); setError(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      await apiUpload(fileUrl(target), fd);
      refresh();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not upload the file");
    } finally {
      setBusyFile(null); setTarget(null);
      if (picker.current) picker.current.value = "";
    }
  };
  const download = async (d: EmployeeDocument) => {
    setError(null);
    try { await apiDownload(fileUrl(d.id), d.file_name ?? `${d.title}`); }
    catch (e) { setError(e instanceof ApiError ? e.message : "Could not download the file"); }
  };
  const detach = async (d: EmployeeDocument) => {
    if (!window.confirm(`Remove the attached file from "${d.title}"? The document record stays.`)) return;
    setBusyFile(d.id); setError(null);
    try { await apiFetch(fileUrl(d.id), { method: "DELETE" }); refresh(); }
    catch (e) { setError(e instanceof ApiError ? e.message : "Could not remove the file"); }
    finally { setBusyFile(null); }
  };
  const text = (s: string) => (s.trim() === "" ? null : s.trim());

  const save = useMutation({
    mutationFn: () => {
      const body = {
        document_type: draft.document_type, title: draft.title.trim(), document_number: text(draft.document_number),
        issue_date: text(draft.issue_date), expiry_date: text(draft.expiry_date), notes: text(draft.notes),
      };
      return editing
        ? apiFetch(`/api/v1/employees/${employeeId}/documents/${editing.id}`, { method: "PATCH", body: JSON.stringify(body) })
        : apiFetch(`/api/v1/employees/${employeeId}/documents`, { method: "POST", body: JSON.stringify(body) });
    },
    onSuccess: () => { setOpen(false); setError(null); refresh(); },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not save the document"),
  });
  const remove = useMutation({
    mutationFn: (id: string) => apiFetch(`/api/v1/employees/${employeeId}/documents/${id}`, { method: "DELETE" }),
    onSuccess: refresh,
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not remove the document"),
  });

  const openNew = () => { setEditing(null); setDraft(EMPTY); setError(null); setOpen(true); };
  const openEdit = (d: EmployeeDocument) => {
    setEditing(d);
    setDraft({ document_type: d.document_type, title: d.title, document_number: d.document_number ?? "", issue_date: d.issue_date ?? "", expiry_date: d.expiry_date ?? "", notes: d.notes ?? "" });
    setError(null);
    setOpen(true);
  };
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => setDraft((d) => ({ ...d, [key]: value }));

  return (
    <Card className="md:col-span-2">
      <div className="mb-3 flex items-center justify-between">
        <div>
          <h2 className="font-display text-lg text-forest">Documents</h2>
          <p className="text-xs text-muted">A register of contracts, IDs, certificates, licences and permits, with expiry dates so renewals are not missed.</p>
        </div>
        {canEdit && <Button variant="ghost" className="px-3 py-1 text-xs" onClick={openNew}>+ Add document</Button>}
      </div>
      {error && !open && <div className="mb-2"><ErrorState message={error} /></div>}
      <input ref={picker} type="file" accept="application/pdf,image/jpeg,image/png,image/webp" className="hidden" aria-label="Choose the scanned file"
        onChange={(e) => { const f = e.target.files?.[0]; if (f) void attach(f); }} />

      {documents.length === 0 ? (
        <p className="text-sm text-muted">No documents recorded yet.</p>
      ) : (
        <ul className="divide-y divide-hairline/60">
          {documents.map((d) => {
            const days = daysUntil(d.expiry_date);
            const expired = days !== null && days < 0;
            const soon = days !== null && days >= 0 && days <= 60;
            return (
              <li key={d.id} className="flex items-start justify-between gap-3 py-2 text-sm">
                <div>
                  <p className="font-medium text-ink">{d.title} <span className="font-normal text-muted">· {typeLabel(d.document_type)}</span></p>
                  <p className="text-xs text-muted">
                    {[d.document_number ? `No. ${d.document_number}` : null, d.issue_date ? `issued ${formatDate(d.issue_date)}` : null].filter(Boolean).join(" · ") || "No number or issue date"}
                  </p>
                  {d.notes && <p className="text-xs text-muted">{d.notes}</p>}
                  <p className="text-xs">
                    {d.has_file ? (
                      <>
                        <button type="button" className="text-forest underline" onClick={() => void download(d)}>{d.file_name ?? "Download file"}</button>
                        <span className="text-muted"> ({fileSize(d.file_size)})</span>
                        {canEdit && (
                          <span className="text-muted">
                            {" · "}<button type="button" disabled={busyFile === d.id} className="text-forest hover:underline" onClick={() => choose(d.id)}>{busyFile === d.id ? "Working…" : "Replace"}</button>
                            {" · "}<button type="button" disabled={busyFile === d.id} className="text-clay hover:underline" onClick={() => void detach(d)}>Remove file</button>
                          </span>
                        )}
                      </>
                    ) : canEdit ? (
                      <button type="button" disabled={busyFile === d.id} className="text-forest hover:underline" onClick={() => choose(d.id)}>{busyFile === d.id ? "Uploading…" : "+ Attach the scanned file (PDF or image)"}</button>
                    ) : <span className="text-muted">No file attached</span>}
                  </p>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  {d.expiry_date && (
                    <span className={`rounded-full px-2 py-0.5 text-xs ${expired ? "bg-clay/10 text-clay" : soon ? "bg-brass/15 text-brass" : "bg-hairline/50 text-muted"}`}>
                      {expired ? `Expired ${-days!} day${-days! === 1 ? "" : "s"} ago` : soon ? `Expires in ${days} day${days === 1 ? "" : "s"}` : `Expires ${formatDate(d.expiry_date)}`}
                    </span>
                  )}
                  {canEdit && (
                    <span className="inline-flex items-center gap-1">
                      <button type="button" title="Edit" aria-label={`Edit ${d.title}`} onClick={() => openEdit(d)}
                        className="rounded p-1 text-muted transition-colors hover:bg-hairline/50 hover:text-forest"><PencilIcon /></button>
                      <button type="button" title="Remove" aria-label={`Remove ${d.title}`} disabled={remove.isPending}
                        onClick={() => { if (window.confirm(`Remove "${d.title}" from the register?`)) remove.mutate(d.id); }}
                        className="rounded p-1 text-muted transition-colors hover:bg-clay/10 hover:text-clay disabled:opacity-50"><TrashIcon /></button>
                    </span>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}

      <Modal open={open} onClose={() => setOpen(false)} title={editing ? "Edit document" : "Add a document"}>
        <form onSubmit={(e) => { e.preventDefault(); setError(null); save.mutate(); }} className="space-y-3">
          {error && <ErrorState message={error} />}
          <Select id="doc-type" label="Type" value={draft.document_type} onChange={(e) => set("document_type", e.target.value)}>
            {DOCUMENT_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
          </Select>
          <Input id="doc-title" label="Title" required value={draft.title} onChange={(e) => set("title", e.target.value)} placeholder="Class BCE driving licence" />
          <Input id="doc-number" label="Document number" value={draft.document_number} onChange={(e) => set("document_number", e.target.value)} />
          <div className="grid grid-cols-2 gap-3">
            <Input id="doc-issue" label="Issue date" type="date" value={draft.issue_date} onChange={(e) => set("issue_date", e.target.value)} />
            <Input id="doc-expiry" label="Expiry date" type="date" value={draft.expiry_date} onChange={(e) => set("expiry_date", e.target.value)} />
          </div>
          <Input id="doc-notes" label="Notes" maxLength={255} value={draft.notes} onChange={(e) => set("notes", e.target.value)} />
          <Button type="submit" disabled={save.isPending} className="w-full">{save.isPending ? "Saving…" : editing ? "Save changes" : "Add document"}</Button>
        </form>
      </Modal>
    </Card>
  );
}
