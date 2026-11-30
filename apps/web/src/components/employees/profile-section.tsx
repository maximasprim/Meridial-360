"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button, Card, ErrorState, Input, Select, Textarea } from "@/components/ui";
import { apiFetch, ApiError } from "@/lib/api";

export interface FieldDef {
  name: string;
  label: string;
  type?: "text" | "date" | "number" | "select" | "textarea";
  options?: { value: string; label: string }[];
  placeholder?: string;
  wide?: boolean;                                         // spans both columns
  display?: (record: Record<string, unknown>) => string | null;   // how the value reads when not editing
}

/** One block of an employee's bio-data: reads as a tidy list, and turns into a small form when Edit is pressed.
 *  Saving sends only the boxes that changed (an emptied box clears the value). */
export function ProfileSection({
  title, hint, fields, record, employeeId, canEdit,
}: {
  title: string;
  hint?: string;
  fields: FieldDef[];
  record: Record<string, unknown>;
  employeeId: string;
  canEdit: boolean;
}) {
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  const asText = (v: unknown) => (v === null || v === undefined ? "" : String(v));

  const save = useMutation({
    mutationFn: (body: Record<string, string | null>) =>
      apiFetch(`/api/v1/employees/${employeeId}`, { method: "PATCH", body: JSON.stringify(body) }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["employee", employeeId] });
      queryClient.invalidateQueries({ queryKey: ["employees"] });
      setEditing(false);
      setError(null);
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not save the changes"),
  });

  const startEditing = () => {
    setDraft(Object.fromEntries(fields.map((f) => [f.name, asText(record[f.name])])));
    setError(null);
    setEditing(true);
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const body: Record<string, string | null> = {};
    for (const f of fields) {
      if ((draft[f.name] ?? "") !== asText(record[f.name])) body[f.name] = (draft[f.name] ?? "").trim() === "" ? null : draft[f.name].trim();
    }
    if (Object.keys(body).length === 0) { setEditing(false); return; }
    save.mutate(body);
  };

  const shown = (f: FieldDef): string => {
    if (f.display) return f.display(record) ?? "";
    const raw = asText(record[f.name]);
    if (f.type === "select") return f.options?.find((o) => o.value === raw)?.label ?? raw;
    return raw;
  };

  return (
    <Card>
      <div className="mb-3 flex items-start justify-between gap-3">
        <div>
          <h2 className="font-display text-lg text-forest">{title}</h2>
          {hint && <p className="text-xs text-muted">{hint}</p>}
        </div>
        {canEdit && !editing && (
          <button type="button" onClick={startEditing} className="rounded border border-hairline px-2 py-0.5 text-xs text-forest hover:bg-forest/5">Edit</button>
        )}
      </div>

      {!editing ? (
        <dl className="grid grid-cols-1 gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
          {fields.map((f) => (
            <div key={f.name} className={f.wide ? "sm:col-span-2" : undefined}>
              <dt className="text-xs text-muted">{f.label}</dt>
              <dd className="whitespace-pre-line text-ink">{shown(f) || <span className="text-muted">-</span>}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <form onSubmit={submit} className="space-y-3">
          {error && <ErrorState message={error} />}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {fields.map((f) => {
              const id = `${employeeId}-${f.name}`;
              const value = draft[f.name] ?? "";
              const set = (v: string) => setDraft((d) => ({ ...d, [f.name]: v }));
              const wrap = f.wide || f.type === "textarea" ? "sm:col-span-2" : undefined;
              return (
                <div key={f.name} className={wrap}>
                  {f.type === "select" ? (
                    <Select id={id} label={f.label} value={value} onChange={(e) => set(e.target.value)}>
                      <option value="">-</option>
                      {f.options?.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                    </Select>
                  ) : f.type === "textarea" ? (
                    <Textarea id={id} label={f.label} rows={3} value={value} onChange={(e) => set(e.target.value)} />
                  ) : (
                    <Input id={id} label={f.label} type={f.type ?? "text"} step={f.type === "number" ? "0.01" : undefined}
                      min={f.type === "number" ? "0" : undefined} placeholder={f.placeholder} value={value} onChange={(e) => set(e.target.value)} />
                  )}
                </div>
              );
            })}
          </div>
          <div className="flex gap-2">
            <Button type="submit" disabled={save.isPending} className="text-xs">{save.isPending ? "Saving…" : "Save"}</Button>
            <Button type="button" variant="ghost" disabled={save.isPending} onClick={() => setEditing(false)} className="text-xs">Cancel</Button>
          </div>
        </form>
      )}
    </Card>
  );
}
