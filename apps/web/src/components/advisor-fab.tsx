"use client";

import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { usePathname } from "next/navigation";
import { Sparkles, X } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { AdvisorChat } from "@/components/advisor-chat";
import { useAdvisorAvailability } from "@/lib/advisor-availability";
import { prefetchChatThread } from "@/lib/use-advisor-chat";
import { useMe } from "@/lib/use-auth";

/**
 * The floating farm-advisor button (bottom right of every admin page) and the chat window it opens. The window is the same chat as
 * the Ask tab, reading the same conversation.
 *
 * Shown only to people who may run the advisor (checked against the loaded permission list, so it never flashes for anyone else),
 * unless the AI is known to be switched off for this farm, and not on the Advisor page itself, where the chat is already on screen.
 * `hidden` is set by the shell when the Advisor is switched off for the farm's plan.
 *
 * It appears at the same moment as the sidebar: the only thing it waits for is the permission list the sidebar also needs. Whether
 * the AI is on is remembered from last time (see advisor-availability.ts) and checked quietly in the background a moment later, so
 * the slow /advisor/status request never holds the button back.
 */
export function AdvisorFab({ hidden = false }: { hidden?: boolean }) {
  const pathname = usePathname();
  const permissions = useMe().data?.permissions;
  const canRun = Array.isArray(permissions) && permissions.includes("advisor.run");
  if (hidden || !canRun || pathname.startsWith("/admin/advisor")) return null;
  return <FabInner />;
}

function FabInner() {
  const queryClient = useQueryClient();
  const { available } = useAdvisorAvailability(1500);   // checked after the page's own first requests, not in competition with them
  const [open, setOpen] = useState(false);
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  if (!mounted || available === false) return null;
  return createPortal(
    <>
      {open && (
        <div
          role="dialog"
          aria-label="Farm advisor chat"
          className="no-print fixed inset-0 z-40 flex flex-col overflow-hidden bg-white shadow-2xl sm:inset-auto sm:bottom-24 sm:right-5 sm:h-[min(40rem,calc(100dvh-8rem))] sm:w-[24rem] sm:rounded-xl sm:border sm:border-hairline"
        >
          <AdvisorChat variant="modal" onClose={() => setOpen(false)} fullPageHref="/admin/advisor?tab=ask" />
        </div>
      )}
      <button
        type="button"
        aria-label={open ? "Close the farm advisor chat" : "Ask the farm advisor"}
        aria-expanded={open}
        title={open ? "Close" : "Ask the farm advisor"}
        onClick={() => setOpen((o) => !o)}
        onPointerEnter={() => { void prefetchChatThread(queryClient); }}      // the conversation is loading by the time it is clicked
        onFocus={() => { void prefetchChatThread(queryClient); }}
        className={`${open ? "" : "advisor-pulse "}no-print fixed bottom-5 right-5 z-20 flex h-14 w-14 items-center justify-center rounded-full bg-[#00a884] text-white shadow-lg transition-colors hover:bg-[#008f72] focus:outline-none focus-visible:ring-2 focus-visible:ring-[#00a884] focus-visible:ring-offset-2`}
      >
        {open ? <X className="h-6 w-6" /> : <Sparkles className="h-6 w-6" />}
      </button>
    </>,
    document.body,
  );
}
