"use client";

import { useEffect, useState } from "react";
import { useAdvisorStatus } from "@/components/advisor-common";
import { useMe } from "@/lib/use-auth";

/**
 * Whether the AI assistant is switched on for this farm - WITHOUT making the screen wait for the answer.
 *
 * The real answer comes from /advisor/status, which is slow (several database queries). Anything that had to wait for it, such as
 * the floating button, appeared seconds after the sidebar. So the last known answer is remembered in the browser (per signed-in
 * user, cleared at sign-out like the cached profile) and used straight away; the live answer arrives in the background and
 * corrects it. With nothing remembered yet the result is `null` ("not known"), which callers treat as "available" - the server
 * remains the authority and refuses a request that is not allowed.
 */
export const AVAILABILITY_KEY = "farm.advisor_available";

export function readAvailability(userId: string | undefined): boolean | null {
  if (!userId || typeof window === "undefined") return null;
  try {
    const saved = JSON.parse(localStorage.getItem(AVAILABILITY_KEY) ?? "null") as { u?: string; a?: boolean } | null;
    return saved && saved.u === userId && typeof saved.a === "boolean" ? saved.a : null;
  } catch {
    return null;
  }
}

export function writeAvailability(userId: string, available: boolean) {
  try { localStorage.setItem(AVAILABILITY_KEY, JSON.stringify({ u: userId, a: available })); } catch { /* private mode: just not remembered */ }
}

/**
 * `available`: true / false from the live answer if it has arrived, else the remembered one, else null (not known).
 * `verifyAfterMs`: wait this long before asking the server, so the check does not compete with the page's own first requests.
 */
export function useAdvisorAvailability(verifyAfterMs = 0) {
  const userId = useMe().data?.user?.id;
  const [go, setGo] = useState(verifyAfterMs === 0);
  const [remembered, setRemembered] = useState<boolean | null>(null);

  useEffect(() => {
    if (verifyAfterMs === 0) return;
    const timer = setTimeout(() => setGo(true), verifyAfterMs);
    return () => clearTimeout(timer);
  }, [verifyAfterMs]);

  useEffect(() => { setRemembered(readAvailability(userId)); }, [userId]);       // read after mount, so server and browser first paint agree

  const status = useAdvisorStatus({ enabled: go });
  const live = status.data?.can_use_ai;
  useEffect(() => { if (userId && live !== undefined) writeAvailability(userId, live); }, [userId, live]);

  return { available: live !== undefined ? live : remembered, status };
}
