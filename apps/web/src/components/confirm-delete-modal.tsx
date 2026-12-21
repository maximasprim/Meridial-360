"use client";

import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button, ErrorState, Input, Modal } from "@/components/ui";
import { apiFetch, ApiError } from "@/lib/api";

/**
 * Confirm-then-delete for any record with a DELETE endpoint. Deleting here can be refused on purpose (the books, the stock
 * ledger or other records depend on the item), so the server's reason is shown inside the dialog instead of a bare failure.
 * `askReason` adds an optional reason that is sent as `?reason=` (used for purchase orders, which are voided and keep it).
 */
export function ConfirmDeleteModal({
  open,
  onClose,
  title,
  message,
  path,
  invalidate,
  onDeleted,
  askReason = false,
  confirmLabel = "Delete",
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  message: string;
  /** The DELETE endpoint for this record. */
  path: string;
  /** react-query keys to refresh after deleting. */
  invalidate: unknown[][];
  /** Runs after a successful delete (e.g. go back to the list). */
  onDeleted?: () => void;
  askReason?: boolean;
  confirmLabel?: string;
}) {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (open) {
      setError(null);
      setReason("");
    }
  }, [open]);

  const remove = useMutation({
    mutationFn: () => apiFetch(askReason && reason.trim() ? `${path}?reason=${encodeURIComponent(reason.trim())}` : path, { method: "DELETE" }),
    onSuccess: () => {
      invalidate.forEach((queryKey) => queryClient.invalidateQueries({ queryKey }));
      onClose();
      onDeleted?.();
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Couldn't delete this. Please try again."),
  });

  return (
    <Modal open={open} onClose={onClose} title={title}>
      <div className="space-y-3">
        {error && <ErrorState message={error} />}
        <p className="text-sm text-ink">{message}</p>
        {askReason && <Input id="delete-reason" label="Reason (optional)" maxLength={255} value={reason} onChange={(e) => setReason(e.target.value)} />}
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="ghost" onClick={onClose}>{error ? "Close" : "Cancel"}</Button>
          {!error && (
            <Button type="button" className="!bg-clay hover:!bg-clay/90" disabled={remove.isPending} onClick={() => remove.mutate()}>
              {remove.isPending ? "Deleting…" : confirmLabel}
            </Button>
          )}
        </div>
      </div>
    </Modal>
  );
}
