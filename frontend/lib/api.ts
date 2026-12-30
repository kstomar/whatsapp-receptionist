"use client";
import { useCallback, useEffect, useRef, useState } from "react";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

function explain(detail: unknown, status: number): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail))
    return detail
      .map((item: { loc?: (string | number)[]; msg?: string }) => {
        const field = item.loc?.filter((part) => part !== "body").join(" ").replaceAll("_", " ");
        return `${field ? `${field}: ` : ""}${(item.msg ?? "").replace("Value error, ", "")}`;
      })
      .join(". ");
  return status >= 500 ? "The server had a problem. Try again." : `Request failed (${status})`;
}

export async function api<T = unknown>(path: string, method = "GET", body?: unknown): Promise<T> {
  const form = body instanceof FormData;
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: { "X-Requested-With": "dashboard", ...(body && !form ? { "Content-Type": "application/json" } : {}) },
      body: form ? body : body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Check your connection.");
  }
  if (response.status === 401 && !path.startsWith("/auth/login")) {
    window.location.href = "/login";
    throw new ApiError(401, "Please sign in");
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(response.status, explain(data.detail, response.status));
  return data as T;
}

/** Load a path, optionally again every few seconds while the tab is visible. */
export function useApi<T>(path: string | null, pollSeconds = 0) {
  const [state, setState] = useState<{ path: string | null; data?: T; error?: string }>({ path: null });
  const current = useRef(path);
  useEffect(() => {
    current.current = path;
  }, [path]);
  const reload = useCallback(async () => {
    if (!path) return;
    try {
      const data = await api<T>(path);
      if (current.current === path) setState({ path, data });
    } catch (error) {
      if (current.current === path) setState((old) => ({ path, data: old.path === path ? old.data : undefined, error: (error as Error).message }));
    }
  }, [path]);
  useEffect(() => {
    void reload();
    if (!pollSeconds) return;
    const timer = setInterval(() => document.visibilityState === "visible" && void reload(), pollSeconds * 1000);
    return () => clearInterval(timer);
  }, [reload, pollSeconds]);
  const fresh = state.path === path;
  return { data: fresh ? state.data : undefined, error: fresh ? state.error : undefined, reload };
}

/** Run a change, tracking whether it is busy and what went wrong. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = useCallback(async (work: () => Promise<unknown>): Promise<boolean> => {
    setBusy(true);
    setError("");
    try {
      await work();
      return true;
    } catch (failure) {
      setError((failure as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, error, run, setError };
}
