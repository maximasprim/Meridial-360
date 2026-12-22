"use client";

import { useEffect, useState } from "react";
import { clsx } from "clsx";
import { AdminShell } from "@/components/admin-shell";
import { AskPanel, HistoryPanel, SettingsPanel } from "@/components/advisor-misc";
import { LibraryPanel, RationsPanel } from "@/components/advisor-rations";
import { TodayPanel } from "@/components/advisor-today";

const TABS = ["Today", "Rations", "Feeds and profiles", "Ask", "History", "Settings"] as const;
type Tab = (typeof TABS)[number];

export default function AdvisorPage() {
  const [tab, setTab] = useState<Tab>("Today");
  // /admin/advisor?tab=ask opens straight on that tab (the floating chat's "open the full page" button uses it)
  useEffect(() => {
    const wanted = new URLSearchParams(window.location.search).get("tab")?.toLowerCase();
    const match = TABS.find((t) => t.toLowerCase() === wanted);
    if (match) setTab(match);
  }, []);
  return (
    <AdminShell>
      <div className="mb-3">
        <h1 className="font-display text-2xl text-forest">Advisor</h1>
        <p className="text-sm text-muted">What needs attention, cheaper and better rations, and answers about your farm, worked out from your own records.</p>
      </div>
      <div className="mb-3 flex flex-wrap gap-1 border-b border-hairline">
        {TABS.map((t) => (
          <button key={t} onClick={() => setTab(t)}
            className={clsx("border-b-2 px-4 py-2 text-sm font-medium transition-colors", tab === t ? "border-brass text-forest" : "border-transparent text-muted hover:text-ink")}>
            {t}
          </button>
        ))}
      </div>
      {tab === "Today" && <TodayPanel />}
      {tab === "Rations" && <RationsPanel />}
      {tab === "Feeds and profiles" && <LibraryPanel />}
      {tab === "Ask" && <AskPanel />}
      {tab === "History" && <HistoryPanel />}
      {tab === "Settings" && <SettingsPanel />}
    </AdminShell>
  );
}
