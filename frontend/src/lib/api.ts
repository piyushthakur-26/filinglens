import { API_URL } from "./config";
import { readSse } from "./sse";
import type { AskEvent, Company, EvalsLatest, ExampleQuestion, PageResponse } from "./types";

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public kind: "rate_limited" | "demo_limit" | "bad_request" | "server" | "network" = "server",
  ) {
    super(message);
  }
}

async function getJson<T>(path: string, init?: RequestInit & { timeoutMs?: number }): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), init?.timeoutMs ?? 45000);
  try {
    const res = await fetch(`${API_URL}${path}`, { ...init, signal: init?.signal ?? controller.signal });
    if (!res.ok) throw new ApiError(`${res.status} ${res.statusText}`, res.status);
    return (await res.json()) as T;
  } catch (err) {
    if (err instanceof ApiError) throw err;
    throw new ApiError("The server is unreachable.", 0, "network");
  } finally {
    clearTimeout(timer);
  }
}

export const api = {
  health: () => getJson<{ status: string }>("/health", { timeoutMs: 90000 }), // also wakes a sleeping API
  companies: () => getJson<Company[]>("/companies"),
  examples: () => getJson<ExampleQuestion[]>("/examples"),
  page: (documentId: number, pageNo: number) =>
    getJson<PageResponse>(`/documents/${documentId}/pages/${pageNo}`),
  evals: async (): Promise<EvalsLatest> => {
    try {
      return await getJson<EvalsLatest>("/evals/latest");
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) return { available: false };
      throw err;
    }
  },
  feedback: (body: {
    rating: 1 | -1;
    request_id?: string;
    thread_id?: string;
    question?: string;
    answer?: string;
    comment?: string;
  }) =>
    getJson<{ id: number }>("/feedback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
};

export function absoluteApiUrl(pathOrUrl: string): string {
  return pathOrUrl.startsWith("http") ? pathOrUrl : `${API_URL}${pathOrUrl}`;
}

export interface AskOptions {
  question: string;
  threadId?: string | null;
  filters?: { tickers?: string[]; fiscal_years?: number[] };
  geminiKey?: string | null;
  signal?: AbortSignal;
}

/** POST /ask and yield parsed SSE events. Throws ApiError for HTTP-level failures (429, 400, 5xx). */
export async function* askStream(opts: AskOptions): AsyncGenerator<AskEvent> {
  const headers: Record<string, string> = { "Content-Type": "application/json", Accept: "text/event-stream" };
  if (opts.geminiKey) headers["X-Gemini-Key"] = opts.geminiKey;
  let res: Response;
  try {
    res = await fetch(`${API_URL}/ask`, {
      method: "POST",
      headers,
      body: JSON.stringify({
        question: opts.question,
        thread_id: opts.threadId ?? undefined,
        filters:
          opts.filters && (opts.filters.tickers?.length || opts.filters.fiscal_years?.length)
            ? opts.filters
            : undefined,
      }),
      signal: opts.signal,
    });
  } catch (err) {
    if ((err as Error).name === "AbortError") return;
    throw new ApiError("The server is unreachable.", 0, "network");
  }
  if (!res.ok || !res.body) {
    let message = `Request failed (${res.status}).`;
    let kind: ApiError["kind"] = res.status >= 500 ? "server" : "bad_request";
    try {
      const body = await res.json();
      message = body.message ?? body.detail ?? message;
      if (res.status === 429) kind = body.error === "demo_limit" ? "demo_limit" : "rate_limited";
    } catch {
      /* not JSON */
    }
    throw new ApiError(message, res.status, kind);
  }
  for await (const message of readSse(res.body, opts.signal)) {
    try {
      yield JSON.parse(message.data) as AskEvent;
    } catch {
      /* ignore malformed event */
    }
  }
}
