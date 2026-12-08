"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Camera } from "lucide-react";
import { Button, ErrorState } from "@/components/ui";
import { apiBlob, apiFetch, apiUpload, ApiError } from "@/lib/api";

const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase()).join("") || "?";

/** The employee's photo (a small one by default), or their initials. The photo is private, so it is fetched with the
 *  signed-in user's token and shown from a temporary local URL - it cannot be opened by pasting an address. */
export function EmployeeAvatar({
  employeeId, name, hasPhoto, version, size = 36, full = false,
}: { employeeId: string; name: string; hasPhoto?: boolean; version?: string | null; size?: number; full?: boolean }) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!hasPhoto) { setUrl(null); return; }
    let alive = true;
    let made: string | null = null;
    apiBlob(`/api/v1/employees/${employeeId}/photo${full ? "" : "?thumb=true"}`)
      .then((b) => { if (alive && b) { made = URL.createObjectURL(b); setUrl(made); } })
      .catch(() => { if (alive) setUrl(null); });
    return () => { alive = false; if (made) URL.revokeObjectURL(made); };
  }, [employeeId, hasPhoto, version, full]);

  const box = { width: size, height: size };
  return url ? (
    // eslint-disable-next-line @next/next/no-img-element
    <img src={url} alt={name} style={box} className="shrink-0 rounded-full bg-paper object-cover" />
  ) : (
    <span style={{ ...box, fontSize: Math.max(11, size / 3) }} aria-hidden
      className="inline-flex shrink-0 items-center justify-center rounded-full bg-forest/10 font-medium text-forest">{initials(name)}</span>
  );
}

/** Phone photos are 3-10 MB; the server takes up to 5 MB, so shrink in the browser first (as the animal photo does). */
async function shrink(file: File, maxEdge = 1600): Promise<Blob> {
  try {
    const bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = Math.min(1, maxEdge / Math.max(bmp.width, bmp.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bmp.width * scale);
    canvas.height = Math.round(bmp.height * scale);
    canvas.getContext("2d")?.drawImage(bmp, 0, 0, canvas.width, canvas.height);
    const blob: Blob | null = await new Promise((res) => canvas.toBlob(res, "image/jpeg", 0.85));
    return blob ?? file;
  } catch {
    return file;
  }
}

/** The employee page's photo: a large avatar with Change and Remove. */
export function EmployeePhoto({
  employeeId, name, hasPhoto, version, canEdit, onChanged,
}: { employeeId: string; name: string; hasPhoto?: boolean; version?: string | null; canEdit: boolean; onChanged: () => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const upload = useCallback(async (file: File) => {
    setBusy(true); setError(null);
    try {
      const fd = new FormData();
      fd.append("file", await shrink(file), "photo.jpg");
      await apiUpload(`/api/v1/employees/${employeeId}/photo`, fd, { method: "PUT" });
      onChanged();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not upload the photo. Check your connection and try again.");
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }, [employeeId, onChanged]);

  const remove = async () => {
    if (!window.confirm("Remove this photo?")) return;
    setBusy(true); setError(null);
    try { await apiFetch(`/api/v1/employees/${employeeId}/photo`, { method: "DELETE" }); onChanged(); }
    catch (e) { setError(e instanceof ApiError ? e.message : "Could not remove the photo"); }
    finally { setBusy(false); }
  };

  return (
    <div className="flex flex-col items-center gap-2">
      <EmployeeAvatar employeeId={employeeId} name={name} hasPhoto={hasPhoto} version={version} size={96} />
      {canEdit && (
        <>
          <input ref={input} type="file" accept="image/*" className="hidden" aria-label="Choose employee photo"
            onChange={(e) => { const f = e.target.files?.[0]; if (f) void upload(f); }} />
          <div className="flex gap-2">
            <Button variant="ghost" disabled={busy} className="px-2 py-1 text-xs" onClick={() => input.current?.click()}>
              <Camera className="mr-1 inline h-3.5 w-3.5" aria-hidden />{busy ? "Working…" : hasPhoto ? "Change" : "Add photo"}
            </Button>
            {hasPhoto && <Button variant="ghost" disabled={busy} className="px-2 py-1 text-xs" onClick={() => void remove()}>Remove</Button>}
          </div>
        </>
      )}
      {error && <div className="max-w-[16rem]"><ErrorState message={error} /></div>}
    </div>
  );
}
