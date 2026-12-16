"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ApiError, askStream } from "@/lib/api";
import {
  type Conversation,
  type Turn,
  geminiKeyStore,
  loadConversations,
  newId,
  saveConversations,
} from "@/lib/history";

export interface Filters {
  tickers: string[];
  fiscalYears: number[];
}

const SLOW_AFTER_MS = 2500; // no first event by then: probably a cold start (Cloud Run scales to zero)

/** Conversation state + streaming. One question at a time; follow-ups reuse the server-side thread. */
export function useResearch() {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [filters, setFilters] = useState<Filters>({ tickers: [], fiscalYears: [] });
  const [geminiKey, setGeminiKeyState] = useState("");
  const [loaded, setLoaded] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- hydrate from browser storage once
    setConversations(loadConversations());
    setGeminiKeyState(geminiKeyStore.get());
    setLoaded(true);
  }, []);

  useEffect(() => {
    if (loaded) saveConversations(conversations);
  }, [conversations, loaded]);

  const active = useMemo(
    () => conversations.find((c) => c.id === activeId) ?? null,
    [conversations, activeId],
  );
  const busy = active?.turns.some((t) => t.status === "streaming") ?? false;

  const updateTurn = useCallback(
    (conversationId: string, turnId: string, patch: (t: Turn) => Partial<Turn>) => {
      setConversations((all) =>
        all.map((c) =>
          c.id !== conversationId
            ? c
            : {
                ...c,
                updatedAt: new Date().toISOString(),
                turns: c.turns.map((t) => (t.id === turnId ? { ...t, ...patch(t) } : t)),
              },
        ),
      );
    },
    [],
  );

  const ask = useCallback(
    async (question: string) => {
      const q = question.trim();
      if (!q || busy) return;
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      let conversation = active;
      if (!conversation) {
        const now = new Date().toISOString();
        conversation = {
          id: newId(),
          title: q.slice(0, 80),
          threadId: null,
          createdAt: now,
          updatedAt: now,
          turns: [],
        };
        const created = conversation;
        setConversations((all) => [created, ...all]);
        setActiveId(created.id);
      }
      const conversationId = conversation.id;
      const turn: Turn = { id: newId(), question: q, status: "streaming", steps: [], startedAt: Date.now() };
      setConversations((all) =>
        all.map((c) => (c.id === conversationId ? { ...c, turns: [...c.turns, turn] } : c)),
      );

      let gotEvent = false;
      const slowTimer = setTimeout(() => {
        if (!gotEvent) updateTurn(conversationId, turn.id, () => ({ slow: true }));
      }, SLOW_AFTER_MS);

      try {
        for await (const event of askStream({
          question: q,
          threadId: conversation.threadId,
          filters: { tickers: filters.tickers, fiscal_years: filters.fiscalYears },
          geminiKey: geminiKey || null,
          signal: controller.signal,
        })) {
          if (!gotEvent) {
            gotEvent = true;
            updateTurn(conversationId, turn.id, () => ({ slow: false }));
          }
          if (event.type === "meta") {
            setConversations((all) =>
              all.map((c) => (c.id === conversationId ? { ...c, threadId: event.thread_id } : c)),
            );
          } else if (event.type === "step") {
            updateTurn(conversationId, turn.id, (t) => ({ steps: [...t.steps, event] }));
          } else if (event.type === "final") {
            updateTurn(conversationId, turn.id, () => ({ status: "done", response: event.response }));
            setConversations((all) =>
              all.map((c) => (c.id === conversationId ? { ...c, threadId: event.response.thread_id } : c)),
            );
          } else if (event.type === "limit") {
            updateTurn(conversationId, turn.id, () => ({
              status: "limit",
              error: { message: event.message, kind: "demo_limit" },
            }));
          } else if (event.type === "error") {
            updateTurn(conversationId, turn.id, () => ({
              status: "error",
              error: { message: event.message, kind: "server" },
            }));
          }
        }
        if (controller.signal.aborted) {
          updateTurn(conversationId, turn.id, (t) =>
            t.status === "streaming" ? { status: "cancelled" } : {},
          );
        }
      } catch (err) {
        const e = err instanceof ApiError ? err : new ApiError("Something went wrong.", 0, "network");
        updateTurn(conversationId, turn.id, () => ({
          status: e.kind === "demo_limit" || e.kind === "rate_limited" ? "limit" : "error",
          error: { message: e.message, kind: e.kind },
        }));
      } finally {
        clearTimeout(slowTimer);
        updateTurn(conversationId, turn.id, (t) =>
          t.status === "streaming"
            ? {
                status: "error",
                error: { message: "The connection closed before the answer arrived.", kind: "network" },
              }
            : { slow: false },
        );
      }
    },
    [active, busy, filters, geminiKey, updateTurn],
  );

  const cancel = useCallback(() => abortRef.current?.abort(), []);

  const newConversation = useCallback(() => {
    abortRef.current?.abort();
    setActiveId(null);
  }, []);

  const removeConversation = useCallback((id: string) => {
    setConversations((all) => all.filter((c) => c.id !== id));
    setActiveId((current) => (current === id ? null : current));
  }, []);

  const clearHistory = useCallback(() => {
    setConversations([]);
    setActiveId(null);
  }, []);

  const setGeminiKey = useCallback((key: string) => {
    geminiKeyStore.set(key.trim());
    setGeminiKeyState(key.trim());
  }, []);

  return {
    conversations,
    active,
    activeId,
    setActiveId,
    busy,
    ask,
    cancel,
    newConversation,
    removeConversation,
    clearHistory,
    filters,
    setFilters,
    geminiKey,
    setGeminiKey,
    loaded,
  };
}
