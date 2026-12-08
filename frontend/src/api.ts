import { useCallback, useEffect, useState } from "react";

export type Provenance = {
  data_source: string;
  adapter: string;
  label: string;
  currency: string;
  cost_basis: string;
  curated_run_id: string | null;
  ml_run_id: string | null;
  model_version: string | null;
  forecast_generated_at: string | null;
  forecast_cutoff?: string;
};

export type Loaded<T> =
  | { state: "loading" }
  | { state: "error"; code: string; reason: string }
  | { state: "ready"; data: T; provenance: Provenance };

// Bearer token for `FINOPS_AUTH_MODE=required`. Kept in memory only: it is never written
// to localStorage, sessionStorage or a cookie, so it disappears with the tab.
let token: string | null = null;
export const AUTH_REQUIRED = "finops:auth-required";

export function setToken(value: string | null): void {
  token = value && value.trim() ? value.trim() : null;
}

function authHeaders(): Record<string, string> {
  return token ? { Authorization: `Bearer ${token}` } : {};
}

function askForToken(status: number): void {
  if (status === 401) window.dispatchEvent(new Event(AUTH_REQUIRED));
}

export type Query = Record<string, string | number | null | undefined>;

export function buildUrl(path: string, query: Query = {}): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== null && value !== undefined && value !== "")
      params.set(key, String(value));
  }
  const text = params.toString();
  return `/api${path}${text ? `?${text}` : ""}`;
}

async function parse<T>(response: Response): Promise<Loaded<T>> {
  const body = await response.json().catch(() => null);
  askForToken(response.status);
  if (!response.ok || !body) {
    return {
      state: "error",
      code: body?.error ?? body?.detail?.error ?? "unavailable",
      reason: body?.reason ?? body?.detail?.reason ?? `HTTP ${response.status}`,
    };
  }
  return { state: "ready", data: body.data, provenance: body.meta.provenance };
}

/** Loads one API resource; `url === null` keeps the hook idle (loading). */
export function useApi<T>(url: string | null): [Loaded<T>, () => void] {
  const [result, setResult] = useState<Loaded<T>>({ state: "loading" });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (url === null) return;
    const controller = new AbortController();
    fetch(url, { signal: controller.signal, headers: authHeaders() })
      .then((response) => parse<T>(response))
      .then((loaded) => setResult(loaded))
      .catch(() => {
        if (!controller.signal.aborted)
          setResult({
            state: "error",
            code: "unavailable",
            reason: "API injoignable",
          });
      });
    return () => controller.abort();
  }, [url, attempt]);
  const reload = useCallback(() => {
    setResult({ state: "loading" });
    setAttempt((value) => value + 1);
  }, []);
  return [result, reload];
}

export type ToolResult = {
  tool: string;
  ok: boolean;
  error: string | null;
  detail: string | null;
  data: unknown;
  period: Record<string, string | null> | null;
  provenance: Provenance | null;
  path?: string;
  template?: string;
  engine?: string;
  truncated?: boolean;
};

export type ChatAnswer = {
  session_id: string;
  provider: string;
  explanation: string | null;
  error: string | null;
  tool_results: ToolResult[];
  unverified_numbers: string[];
};

export async function askAssistant(
  question: string,
  sessionId: string | null,
): Promise<ChatAnswer> {
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify({ question, session_id: sessionId }),
    signal: AbortSignal.timeout(30000),
  });
  askForToken(response.status);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return (await response.json()) as ChatAnswer;
}
