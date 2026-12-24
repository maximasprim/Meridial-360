"use client";

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { clsx } from "clsx";
import { AlertCircle, ArrowDown, CheckCheck, Clock, Maximize2, MoreVertical, Send, Sparkles, Trash2, X } from "lucide-react";
import { ChatText } from "@/components/chat-text";
import { errMsg } from "@/components/advisor-common";
import { useAdvisorAvailability } from "@/lib/advisor-availability";
import { buildThread, clockTime, toolsLabel, type ChatMessage } from "@/lib/chat-format";
import { useChatThread, useClearChat, useSendChat } from "@/lib/use-advisor-chat";
import { useMe } from "@/lib/use-auth";

/**
 * The conversation with the farm advisor, laid out like a chat app. The same component is the Ask tab (`page`) and the floating
 * chat (`modal`); both read one shared conversation, so what is said in one is there in the other. The conversation is kept on the
 * server per person, and the advisor is shown the recent part of it as its memory.
 */
export const SUGGESTIONS = [
  "Which animals are furthest behind target, and by how much?",
  "Will my feed last the week?",
  "How did my milk production change over the last two weeks?",
  "What are my biggest expenses this month?",
  "Who owes me the most money?",
];

const MAX_LEN = 1000;
const WALLPAPER = {
  backgroundColor: "#efeae2",
  backgroundImage: "radial-gradient(rgba(11,20,26,0.05) 1px, transparent 1px)",
  backgroundSize: "22px 22px",
} as const;

interface Pending { text: string; failed: boolean; error?: string }

export function AdvisorChat({ variant, onClose, fullPageHref }: { variant: "page" | "modal"; onClose?: () => void; fullPageHref?: string }) {
  const { available, status } = useAdvisorAvailability();
  const thread = useChatThread();
  const send = useSendChat();
  const clear = useClearChat();
  // "off" only once we KNOW the assistant is off. While that is still being checked the box stays usable; the server is the
  // authority and gives a plain reason if a message is not allowed.
  const off = available === false;
  const farmName = useMe().data?.organization?.name?.trim() || null;           // the same name the sidebar shows

  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const [showJump, setShowJump] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const [fillHeight, setFillHeight] = useState<number | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const stick = useRef(true);                                  // the view is at (or near) the newest message, so new ones scroll into view
  const heightBefore = useRef<number | null>(null);            // set while loading earlier messages, to keep the view where it was

  const items = useMemo(() => buildThread(thread.messages), [thread.messages]);
  const empty = !thread.isLoading && thread.messages.length === 0 && !pending;

  // keep the newest message in view; after loading earlier messages, hold the reader's place instead
  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el) return;
    if (heightBefore.current !== null) {
      el.scrollTop += el.scrollHeight - heightBefore.current;
      heightBefore.current = null;
      return;
    }
    if (stick.current) el.scrollTop = el.scrollHeight;
  }, [items, pending, send.isPending]);

  // On the Ask tab the chat takes all the room left under the page heading and tabs, so the message box sits at the bottom of the
  // window whatever the screen size or however the heading wraps. (It measures its real space rather than guessing a fixed offset.)
  useLayoutEffect(() => {
    if (variant !== "page") return;
    const measure = () => {
      const el = root.current;
      if (!el) return;
      const main = el.closest("main");
      const rect = el.getBoundingClientRect();
      if (main) {
        const mainRect = main.getBoundingClientRect();
        const topInMain = rect.top - mainRect.top + main.scrollTop;
        const bottomPad = parseFloat(getComputedStyle(main).paddingBottom) || 0;
        setFillHeight(Math.max(416, Math.floor(main.clientHeight - topInMain - bottomPad)));
      } else {
        setFillHeight(Math.max(416, Math.floor(window.innerHeight - rect.top - 8)));
      }
    };
    measure();
    window.addEventListener("resize", measure);
    const observer = typeof ResizeObserver !== "undefined" && root.current?.closest("main") ? new ResizeObserver(measure) : null;
    if (observer) observer.observe(root.current!.closest("main")!);
    document.fonts?.ready.then(measure).catch(() => {});
    return () => { window.removeEventListener("resize", measure); observer?.disconnect(); };
  }, [variant]);

  // the composer grows with what is typed (up to a few lines)
  useLayoutEffect(() => {
    const ta = composer.current;
    if (!ta) return;
    ta.style.height = "auto";
    ta.style.height = `${Math.min(ta.scrollHeight, 140)}px`;
  }, [draft]);

  useEffect(() => { if (variant === "modal") composer.current?.focus(); }, [variant]);

  const onScroll = () => {
    const el = scroller.current;
    if (!el) return;
    const near = el.scrollHeight - el.scrollTop - el.clientHeight < 96;
    stick.current = near;
    setShowJump(!near);
  };
  const jumpToLatest = () => { const el = scroller.current; if (el) { stick.current = true; el.scrollTo({ top: el.scrollHeight, behavior: "smooth" }); } };
  const loadEarlier = () => { heightBefore.current = scroller.current?.scrollHeight ?? null; thread.fetchNextPage(); };

  const submit = (raw: string) => {
    const text = raw.trim();
    if (!text || send.isPending || off) return;
    stick.current = true;
    setPending({ text, failed: false });
    setDraft("");
    send.mutate(text, {
      onSuccess: () => setPending(null),
      onError: (e) => setPending({ text, failed: true, error: errMsg(e, "The assistant could not answer right now.") }),
    });
  };
  const dismissFailed = () => { if (pending?.failed) { setDraft(pending.text); setPending(null); composer.current?.focus(); } };

  const typing = send.isPending;
  const showTyping = typing || (pending !== null && !pending.failed);

  return (
    <div
      ref={root}
      style={variant === "page" && fillHeight ? { height: fillHeight } : undefined}
      className={clsx("flex min-h-0 flex-col overflow-hidden bg-[#efeae2]", variant === "page" ? "h-[calc(100dvh-13rem)] min-h-[26rem] rounded-lg border border-hairline" : "h-full")}
      data-testid="advisor-chat"
    >
      {/* ---- header */}
      <div className={clsx("relative flex shrink-0 items-center border-b border-[#d1d7db] bg-[#f0f2f5]", variant === "modal" ? "gap-2 px-3 py-1.5" : "gap-3 px-4 py-2.5")}>
        <span className={clsx("flex shrink-0 items-center justify-center rounded-full bg-[#00a884] text-white", variant === "modal" ? "h-8 w-8" : "h-10 w-10")} aria-hidden="true"><Sparkles className={variant === "modal" ? "h-4 w-4" : "h-5 w-5"} /></span>
        <div className="min-w-0 flex-1">
          <p className={clsx("font-medium leading-tight text-[#111b21]", variant === "modal" ? "line-clamp-2 text-sm" : "truncate text-[15px]")} title={farmName ?? undefined}>{farmName ?? "Farm advisor"}</p>
          <p className="truncate text-xs text-[#667781]">
            {showTyping ? "looking at your records…"
              : farmName ? (variant === "modal" ? "Farm advisor" : "Farm advisor · answers from your records")
              : variant === "modal" ? "from your records" : "answers from your records · advice only"}
          </p>
        </div>
        {variant === "modal" && fullPageHref && (
          <Link href={fullPageHref} onClick={onClose} aria-label="Open the full page" title="Open the full page" className="rounded-full p-1.5 text-[#54656f] hover:bg-black/5"><Maximize2 className="h-[18px] w-[18px]" /></Link>
        )}
        <div className="relative">
          <button type="button" aria-label="Chat options" aria-haspopup="menu" aria-expanded={menuOpen} onClick={() => setMenuOpen((o) => !o)} className={clsx("rounded-full", variant === "modal" ? "p-1.5" : "p-2", "text-[#54656f] hover:bg-black/5")}><MoreVertical className="h-5 w-5" /></button>
          {menuOpen && (
            <div role="menu" className="absolute right-0 top-full z-10 mt-1 w-44 overflow-hidden rounded-md border border-[#d1d7db] bg-white py-1 text-sm shadow-lg">
              <button type="button" role="menuitem" disabled={thread.messages.length === 0 && !pending} onClick={() => { setMenuOpen(false); setConfirmClear(true); }}
                className="flex w-full items-center gap-2 px-3 py-2 text-left text-[#111b21] hover:bg-[#f0f2f5] disabled:opacity-40"><Trash2 className="h-4 w-4" /> Clear chat</button>
            </div>
          )}
        </div>
        {variant === "modal" && onClose && (
          <button type="button" aria-label="Close chat" onClick={onClose} className="rounded-full p-1.5 text-[#54656f] hover:bg-black/5"><X className="h-5 w-5" /></button>
        )}
      </div>

      {confirmClear && (
        <div role="alertdialog" aria-label="Clear this chat?" className="shrink-0 border-b border-[#d1d7db] bg-white px-4 py-3 text-sm text-[#111b21]">
          <p>Clear this whole conversation? The advisor will forget it, too. Your History tab keeps its log.</p>
          {clear.isError && <p className="mt-1 text-xs text-clay">Could not clear the chat. Please try again.</p>}
          <div className="mt-2 flex justify-end gap-2">
            <button type="button" onClick={() => setConfirmClear(false)} className="rounded-md px-3 py-1.5 text-[#54656f] hover:bg-[#f0f2f5]">Cancel</button>
            <button type="button" disabled={clear.isPending} onClick={() => clear.mutate(undefined, { onSuccess: () => { setConfirmClear(false); setPending(null); } })}
              className="rounded-md bg-clay px-3 py-1.5 font-medium text-white hover:bg-clay/90 disabled:opacity-60">{clear.isPending ? "Clearing…" : "Clear chat"}</button>
          </div>
        </div>
      )}

      {/* ---- the conversation */}
      <div className="relative min-h-0 flex-1">
        <div ref={scroller} onScroll={onScroll} role="log" aria-live="polite" aria-label="Conversation with the farm advisor" className="h-full overflow-y-auto px-3 py-3 sm:px-5" style={WALLPAPER}>
          <p className="mx-auto mb-3 max-w-md rounded-lg bg-[#fff5c4] px-3 py-1.5 text-center text-[12px] leading-snug text-[#54656f] shadow-sm">
            Advice to consider. It only sees the records you are allowed to see, does not diagnose illness, and changes nothing.
          </p>

          {thread.hasNextPage && (
            <div className="mb-3 flex justify-center">
              <button type="button" onClick={loadEarlier} disabled={thread.isFetchingNextPage} className="rounded-full bg-white px-4 py-1.5 text-xs font-medium text-[#00a884] shadow-sm hover:bg-[#f0f2f5] disabled:opacity-60">
                {thread.isFetchingNextPage ? "Loading…" : "Load earlier messages"}
              </button>
            </div>
          )}
          {thread.isLoading && <p className="py-8 text-center text-sm text-[#667781]">Loading your conversation…</p>}
          {thread.error && <p className="rounded-md bg-white px-3 py-2 text-center text-sm text-clay">{errMsg(thread.error, "Could not load your conversation.")}</p>}

          {empty && (
            <div className="mx-auto mt-4 max-w-md text-center">
              <p className="mb-3 text-sm text-[#54656f]">Ask about your farm in plain words.</p>
              <div className="flex flex-wrap justify-center gap-2">
                {SUGGESTIONS.map((s) => (
                  <button key={s} type="button" disabled={off} onClick={() => submit(s)} className="rounded-full border border-[#d1d7db] bg-white px-3 py-1.5 text-left text-xs text-[#111b21] shadow-sm hover:bg-[#f0f2f5] disabled:opacity-50">{s}</button>
                ))}
              </div>
            </div>
          )}

          {items.map((item) =>
            item.kind === "day" ? (
              <div key={`d-${item.key}`} className="my-3 flex justify-center"><span className="rounded-lg bg-white/90 px-3 py-1 text-xs text-[#54656f] shadow-sm">{item.label}</span></div>
            ) : (
              <Bubble key={item.message.id} message={item.message} startsRun={item.startsRun} />
            ),
          )}

          {pending && <PendingBubble pending={pending} onRetry={() => { const t = pending.text; setPending(null); submit(t); }} onDismiss={dismissFailed} />}
          {showTyping && <TypingBubble />}
        </div>
        {showJump && (
          <button type="button" aria-label="Jump to the latest message" onClick={jumpToLatest} className="absolute bottom-3 right-4 flex h-9 w-9 items-center justify-center rounded-full bg-white text-[#54656f] shadow-md hover:bg-[#f0f2f5]"><ArrowDown className="h-5 w-5" /></button>
        )}
      </div>

      {/* ---- the message box, always at the bottom */}
      {off && status.data && (
        <p className="shrink-0 border-t border-[#d1d7db] bg-[#fff5c4] px-4 py-2 text-xs text-[#54656f]"><span className="font-medium text-[#111b21]">AI assistant is off.</span> {status.data.unavailable_reason}</p>
      )}
      <form onSubmit={(e) => { e.preventDefault(); submit(draft); }} className="flex shrink-0 items-end gap-2 bg-[#f0f2f5] px-3 py-2.5">
        <div className="relative min-w-0 flex-1">
          <textarea
            ref={composer}
            rows={1}
            value={draft}
            maxLength={MAX_LEN}
            disabled={off}
            aria-label="Message"
            placeholder={off ? "The AI assistant is off" : "Ask a question about your farm…"}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit(draft); } }}
            className="block max-h-36 min-h-[42px] w-full resize-none rounded-lg border-0 bg-white px-3 py-2.5 text-[15px] leading-snug text-[#111b21] outline-none placeholder:text-[#667781] focus:ring-1 focus:ring-[#00a884] disabled:opacity-60"
          />
          {draft.length > MAX_LEN - 100 && <span className="pointer-events-none absolute -top-5 right-1 text-[11px] text-[#667781]">{draft.length}/{MAX_LEN}</span>}
        </div>
        <button type="submit" aria-label="Send" disabled={off || send.isPending || !draft.trim()} className="mb-0.5 flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[#00a884] text-white transition-colors hover:bg-[#008f72] disabled:cursor-not-allowed disabled:opacity-40">
          <Send className="h-5 w-5" />
        </button>
      </form>
    </div>
  );
}

// -------------------------------------------------------------------------------------------------------- bubbles
const SHADOW = "shadow-[0_1px_0.5px_rgba(11,20,26,0.13)]";

function Bubble({ message, startsRun }: { message: ChatMessage; startsRun: boolean }) {
  const mine = message.role === "user";
  const looked = toolsLabel(message.tools_used);
  return (
    <div className={clsx("flex", mine ? "justify-end" : "justify-start", startsRun ? "mt-2" : "mt-0.5")}>
      <div className={clsx("relative max-w-[85%] rounded-lg px-2.5 pb-1 pt-1.5 text-[14.2px] leading-[1.35] text-[#111b21]", SHADOW, mine ? "bg-[#d9fdd3]" : "bg-white", startsRun && (mine ? "rounded-tr-none" : "rounded-tl-none"))}>
        {startsRun && <Tail mine={mine} />}
        {mine ? <p className="whitespace-pre-wrap break-words">{message.text}</p> : <ChatText text={message.text} />}
        {looked && <p className="mt-1 text-[11.5px] italic text-[#667781]">Looked at: {looked}</p>}
        <p className="mt-0.5 flex items-center justify-end gap-1 text-[11px] text-[#667781]">
          {clockTime(message.created_at)}
          {mine && <CheckCheck className="h-4 w-4 text-[#53bdeb]" aria-label="Answered" />}
        </p>
      </div>
    </div>
  );
}

function Tail({ mine, failed = false }: { mine: boolean; failed?: boolean }) {
  return mine
    ? <span aria-hidden="true" className={clsx("absolute -right-2 top-0 h-0 w-0 border-b-8 border-l-8 border-b-transparent", failed ? "border-l-[#fde8e4]" : "border-l-[#d9fdd3]")} />
    : <span aria-hidden="true" className="absolute -left-2 top-0 h-0 w-0 border-b-8 border-r-8 border-b-transparent border-r-white" />;
}

function PendingBubble({ pending, onRetry, onDismiss }: { pending: Pending; onRetry: () => void; onDismiss: () => void }) {
  return (
    <div className="mt-2 flex justify-end">
      <div className={clsx("relative max-w-[85%] rounded-lg rounded-tr-none px-2.5 pb-1 pt-1.5 text-[14.2px] leading-[1.35] text-[#111b21]", SHADOW, pending.failed ? "bg-[#fde8e4]" : "bg-[#d9fdd3]")}>
        <Tail mine failed={pending.failed} />
        <p className="whitespace-pre-wrap break-words">{pending.text}</p>
        {pending.failed ? (
          <div className="mt-1 border-t border-black/10 pt-1">
            <p className="flex items-start gap-1 text-xs text-clay"><AlertCircle className="mt-px h-3.5 w-3.5 shrink-0" /> <span>Not sent. {pending.error}</span></p>
            <div className="mt-1 flex justify-end gap-3 text-xs font-medium">
              <button type="button" onClick={onDismiss} className="text-[#54656f] hover:underline">Edit</button>
              <button type="button" onClick={onRetry} className="text-[#00a884] hover:underline">Try again</button>
            </div>
          </div>
        ) : (
          <p className="mt-0.5 flex items-center justify-end gap-1 text-[11px] text-[#667781]"><Clock className="h-3 w-3" aria-label="Sending" /></p>
        )}
      </div>
    </div>
  );
}

function TypingBubble() {
  return (
    <div className="mt-2 flex justify-start" role="status" aria-label="The advisor is looking at your records">
      <div className={clsx("relative flex items-center gap-1 rounded-lg rounded-tl-none bg-white px-3.5 py-3", SHADOW)}>
        <Tail mine={false} />
        {[0, 150, 300].map((delay) => <span key={delay} className="h-2 w-2 animate-bounce rounded-full bg-[#8696a0]" style={{ animationDelay: `${delay}ms` }} />)}
      </div>
    </div>
  );
}
