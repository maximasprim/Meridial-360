"use client";

import { useMemo } from "react";
import { useInfiniteQuery, useMutation, useQueryClient, type InfiniteData, type QueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/lib/api";
import type { ChatMessage, ChatPage, ChatSendResponse } from "@/lib/advisor-types";

/** One cache entry holds the conversation, so the Ask tab and the floating chat always show the same thread. */
export const CHAT_KEY = ["advisor-chat"] as const;
type ChatData = InfiniteData<ChatPage, number | null>;
const PAGE = 30;
const fetchPage = (before: number | null) => apiFetch<ChatPage>(`/api/v1/advisor/chat?limit=${PAGE}${before ? `&before=${before}` : ""}`);

/** Starts loading the conversation in the background (the floating button does this on hover, so the window opens already filled). */
export function prefetchChatThread(queryClient: QueryClient) {
  return queryClient.prefetchInfiniteQuery<ChatPage, Error, ChatData, readonly string[], number | null>({
    queryKey: CHAT_KEY, initialPageParam: null, queryFn: ({ pageParam }) => fetchPage(pageParam), staleTime: 60_000,
  });
}

/** The person's conversation, oldest message first. Page 0 is the newest; "load earlier" fetches older pages behind it. */
export function useChatThread(enabled = true) {
  const query = useInfiniteQuery<ChatPage, Error, ChatData, readonly string[], number | null>({
    queryKey: CHAT_KEY,
    initialPageParam: null,
    queryFn: ({ pageParam }) => fetchPage(pageParam),
    getNextPageParam: (last) => (last.has_more && last.messages.length > 0 ? last.messages[0].seq : undefined),
    enabled,
    staleTime: 60_000,
  });
  const messages: ChatMessage[] = useMemo(() => (query.data ? [...query.data.pages].reverse().flatMap((p) => p.messages) : []), [query.data]);
  return { ...query, messages };
}

/**
 * Sends a message. The cache is updated here, inside the request, rather than in a component callback, so the answer is not lost
 * if the chat window is closed (or the page changed) while the advisor is still working.
 */
export function useSendChat() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (text: string) => {
      const res = await apiFetch<ChatSendResponse>("/api/v1/advisor/chat", { method: "POST", body: JSON.stringify({ text }) });
      await queryClient.cancelQueries({ queryKey: CHAT_KEY });          // a refetch already under way would overwrite the new messages with older data
      queryClient.setQueryData<ChatData>(CHAT_KEY, (old) => {
        const added = [res.user, res.assistant];
        if (!old || old.pages.length === 0) return { pages: [{ messages: added, has_more: false }], pageParams: [null] };
        const [newest, ...older] = old.pages;
        const have = new Set(newest.messages.map((m) => m.id));
        return { ...old, pages: [{ ...newest, messages: [...newest.messages, ...added.filter((m) => !have.has(m.id))] }, ...older] };
      });
      queryClient.invalidateQueries({ queryKey: ["advisor-status"] });    // the usage counters moved
      queryClient.invalidateQueries({ queryKey: ["advisor-history"] });   // the answer is also logged on the History tab
      return res;
    },
  });
}

export function useClearChat() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      await apiFetch("/api/v1/advisor/chat", { method: "DELETE" });
      await queryClient.cancelQueries({ queryKey: CHAT_KEY });
      queryClient.setQueryData<ChatData>(CHAT_KEY, { pages: [{ messages: [], has_more: false }], pageParams: [null] });
    },
  });
}
