"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, ErrorState, Input, Modal, StatusBadge, Textarea } from "@/components/ui";
import { ApiError, apiFetch } from "@/lib/api";
import { useCan } from "@/lib/use-auth";
import type { Animal, AnimalEvent } from "@/lib/types";

/** The number an animal had before it was set aside (the backend renames a deleted animal's number to free it). */
export const originalNumber = (animalNumber: string) => animalNumber.replace(/~void-[0-9a-f]{8}$/, "");

interface VoidCheck {
  can_void: boolean;
  blockers: string[];
  original_animal_number: string;
  acquisition_cost_to_reverse: string;
}

const refresh = (qc: ReturnType<typeof useQueryClient>, id: string) => {
  qc.invalidateQueries({ queryKey: ["animal", id] });
  qc.invalidateQueries({ queryKey: ["livestock"] });
  qc.invalidateQueries({ queryKey: ["livestock", "voided"] });
};

/** "Delete (entered by mistake)" - for people holding livestock.delete. Checks first, asks for a reason, then deletes. */
export function DeleteAnimalButton({ animal }: { animal: Animal }) {
  const can = useCan();
  const router = useRouter();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  const check = useQuery<VoidCheck>({
    queryKey: ["animal", animal.id, "void-check"],
    queryFn: () => apiFetch<VoidCheck>(`/api/v1/livestock/${animal.id}/void-check`),
    enabled: open,
    staleTime: 0,
    gcTime: 0,
  });
  const voidIt = useMutation({
    mutationFn: () => apiFetch(`/api/v1/livestock/${animal.id}/void`, { method: "POST", body: JSON.stringify({ reason: reason.trim() }) }),
    onSuccess: () => {
      refresh(qc, animal.id);
      setOpen(false);
      router.push("/admin/livestock");
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not delete this animal"),
  });

  // Offered on every animal that is not already deleted: when something blocks it (e.g. it was sold), the dialog says exactly what
  // and how to undo it, instead of leaving the person with no button and no explanation.
  if (!can("livestock.delete") || animal.status === "voided") return null;
  const cost = Number(check.data?.acquisition_cost_to_reverse ?? 0);
  const close = () => { setOpen(false); setError(null); setReason(""); };

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="rounded border border-clay/40 px-2 py-0.5 text-xs text-clay hover:bg-clay/5"
        title="Remove an animal that was registered by mistake"
      >
        Delete
      </button>
      <Modal open={open} onClose={close} title={`Delete ${animal.animal_number}?`}>
        {check.isLoading && <p className="text-sm text-muted">Checking…</p>}
        {check.error && <ErrorState message={check.error instanceof ApiError ? check.error.message : "Could not check this animal"} />}
        {check.data && !check.data.can_void && (
          <div className="space-y-3 text-sm">
            <p className="text-ink">This animal can&apos;t be deleted because:</p>
            <ul className="list-disc space-y-1 pl-5 text-clay">
              {check.data.blockers.map((b) => <li key={b}>{b.charAt(0).toUpperCase() + b.slice(1)}</li>)}
            </ul>
            <p className="text-muted">
              Animals with real records have to keep them. Use <span className="font-medium">Change status → archived</span> to take it out of
              the herd instead.
            </p>
            <div className="flex justify-end"><Button variant="ghost" onClick={close}>Close</Button></div>
          </div>
        )}
        {check.data?.can_void && (
          <form
            className="space-y-4"
            onSubmit={(e) => { e.preventDefault(); setError(null); voidIt.mutate(); }}
          >
            <p className="text-sm text-ink">
              Use this for an animal that was registered <span className="font-medium">by mistake</span>. It disappears from the herd, lists, search and reports.
            </p>
            <ul className="list-disc space-y-1 pl-5 text-sm text-muted">
              <li>
                The number <span className="font-mono text-ink">{originalNumber(animal.animal_number)}</span> becomes free to use again.
              </li>
              {cost > 0 && <li>Its purchase cost (KES {cost.toLocaleString()}) is reversed in Finance with an offsetting entry.</li>}
              <li>Nothing is erased: the record is kept, and an owner can restore it later.</li>
            </ul>
            <Textarea
              label="Why are you deleting it?"
              required
              minLength={3}
              maxLength={255}
              rows={3}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="e.g. Entered twice; wrong tag number"
            />
            {error && <ErrorState message={error} />}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={close}>Cancel</Button>
              <Button type="submit" disabled={voidIt.isPending || reason.trim().length < 3} className="!bg-clay hover:!bg-clay/90">
                {voidIt.isPending ? "Deleting…" : "Delete animal"}
              </Button>
            </div>
          </form>
        )}
      </Modal>
    </>
  );
}

/** Shown at the top of a deleted animal's page: what happened, and the way back. */
export function VoidedBanner({ animal }: { animal: Animal }) {
  const can = useCan();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [number, setNumber] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  const timeline = useQuery<AnimalEvent[]>({
    queryKey: ["animal", animal.id, "timeline"],
    queryFn: () => apiFetch<AnimalEvent[]>(`/api/v1/livestock/${animal.id}/timeline`),
    enabled: animal.status === "voided",
  });
  const restore = useMutation({
    mutationFn: () => apiFetch(`/api/v1/livestock/${animal.id}/restore`, {
      method: "POST",
      body: JSON.stringify({ animal_number: number.trim() || undefined, reason: reason.trim() || undefined }),
    }),
    onSuccess: () => { refresh(qc, animal.id); qc.invalidateQueries({ queryKey: ["animal", animal.id, "timeline"] }); setOpen(false); setError(null); },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not restore this animal"),
  });

  if (animal.status !== "voided") return null;
  const ev = [...(timeline.data ?? [])].reverse().find((e) => e.event_type === "voided");
  const why = typeof ev?.data?.reason === "string" ? ev.data.reason : null;
  const original = typeof ev?.data?.original_animal_number === "string" ? ev.data.original_animal_number : originalNumber(animal.animal_number);

  return (
    <div className="mb-6 rounded-lg border border-clay/30 bg-clay/5 px-4 py-3 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="font-medium text-clay">This animal was deleted (entered by mistake).</p>
          <p className="text-muted">
            It was <span className="font-mono text-ink">{original}</span>
            {why ? <> · reason: {why}</> : null}. It no longer appears in the herd, lists, search or reports.
          </p>
        </div>
        {can("livestock.delete") && (
          <Button variant="ghost" onClick={() => { setNumber(original); setOpen(true); }}>Restore</Button>
        )}
      </div>
      <Modal open={open} onClose={() => { setOpen(false); setError(null); }} title="Restore this animal?">
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); setError(null); restore.mutate(); }}>
          <p className="text-sm text-muted">
            It goes back into the herd with its history, and its purchase cost goes back on the books.
          </p>
          <Input label="Animal number" required value={number} onChange={(e) => setNumber(e.target.value)} maxLength={64} />
          <p className="-mt-2 text-xs text-muted">Change this only if the original number has since been given to another animal.</p>
          <Textarea label="Reason (optional)" rows={2} maxLength={255} value={reason} onChange={(e) => setReason(e.target.value)} />
          {error && <ErrorState message={error} />}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
            <Button type="submit" disabled={restore.isPending || !number.trim()}>{restore.isPending ? "Restoring…" : "Restore animal"}</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}

/** Under the Livestock list: the animals that were deleted by mistake, so an owner can find one to restore. Only for people
 *  holding livestock.delete, and only loaded when opened. */
export function VoidedAnimalsPanel() {
  const can = useCan();
  const [open, setOpen] = useState(false);
  const { data, isLoading, error } = useQuery<Animal[]>({
    queryKey: ["livestock", "voided"],
    queryFn: () => apiFetch<Animal[]>("/api/v1/livestock?status=voided&page_size=200"),
    enabled: open,
  });
  if (!can("livestock.delete")) return null;
  return (
    <div className="mt-6">
      <button type="button" onClick={() => setOpen((v) => !v)} className="text-sm text-muted underline-offset-2 hover:text-ink hover:underline">
        {open ? "Hide" : "Show"} deleted animals
      </button>
      {open && (
        <div className="mt-3 rounded-lg border border-hairline bg-paper px-4 py-3 text-sm">
          {isLoading && <p className="text-muted">Loading…</p>}
          {error && <ErrorState message={error instanceof ApiError ? error.message : "Failed to load deleted animals"} />}
          {data && data.length === 0 && <p className="text-muted">No animals have been deleted.</p>}
          {data && data.length > 0 && (
            <ul className="divide-y divide-hairline">
              {data.map((a) => (
                <li key={a.id} className="flex items-center justify-between gap-3 py-2">
                  <span>
                    <span className="font-mono text-ink">{originalNumber(a.animal_number)}</span>
                    <span className="ml-2 capitalize text-muted">{a.species}{a.breed ? ` · ${a.breed}` : ""}</span>
                  </span>
                  <span className="flex items-center gap-3">
                    <StatusBadge status={a.status} />
                    <Link href={`/admin/livestock/${a.id}`} className="text-forest hover:underline">Open to restore</Link>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
