/** Conversation history in browser storage only (nothing about the user is stored server-side). */

import type { AnswerResponse, StepEvent } from "./types";

export type TurnStatus = "streaming" | "done" | "error" | "limit" | "cancelled";

export interface Turn {
  id: string;
  question: string;
  status: TurnStatus;
  steps: StepEvent[];
  response?: AnswerResponse;
  error?: { message: string; kind: string };
  startedAt: number;
  slow?: boolean;
}

export interface Conversation {
  id: string;
  title: string;
  threadId: string | null;
  createdAt: string;
  updatedAt: string;
  turns: Turn[];
}

const STORAGE_SLOT = "filinglens.conversations.v1";
const MAX_CONVERSATIONS = 30;

export function loadConversations(): Conversation[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(STORAGE_SLOT);
    const parsed = raw ? (JSON.parse(raw) as Conversation[]) : [];
    // a reload mid-answer leaves a turn "streaming": show it as cancelled
    return parsed.map((c) => ({
      ...c,
      turns: c.turns.map((t) => (t.status === "streaming" ? { ...t, status: "cancelled" as const } : t)),
    }));
  } catch {
    return [];
  }
}

export function saveConversations(conversations: Conversation[]): void {
  try {
    window.localStorage.setItem(STORAGE_SLOT, JSON.stringify(conversations.slice(0, MAX_CONVERSATIONS)));
  } catch {
    /* storage full or disabled: history is best-effort */
  }
}

export function newId(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

const KEY_STORAGE = "filinglens.geminiKey";

export const geminiKeyStore = {
  get: (): string => (typeof window === "undefined" ? "" : (window.localStorage.getItem(KEY_STORAGE) ?? "")),
  set: (key: string) =>
    key ? window.localStorage.setItem(KEY_STORAGE, key) : window.localStorage.removeItem(KEY_STORAGE),
};
