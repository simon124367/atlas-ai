"use client";
import useSWR, { type SWRConfiguration } from "swr";

export class ApiError extends Error {
  constructor(message: string, public fix?: string | null, public status?: number) { super(message); }
}
export async function call<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch("/api" + path, { method, headers: body === undefined ? undefined : { "content-type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch { throw new ApiError("The connection to ATLAS was lost.", "Check that the app is still running, then try again."); }
  if (r.status === 401 && location.pathname !== "/login") { location.href = "/login"; }
  const d = await r.json().catch(() => null);
  if (!r.ok) {
    const det = Array.isArray(d?.detail) ? d.detail[0]?.msg?.replace(/^Value error, /, "") : d?.detail;
    throw new ApiError(d?.error ?? det ?? "Something went wrong on the server.", d?.fix, r.status);
  }
  return d as T;
}
export function useApi<T>(path: string | null, opt?: SWRConfiguration<T, ApiError>) {
  return useSWR<T, ApiError>(path, (p: string) => call<T>(p), { revalidateOnFocus: false, shouldRetryOnError: false, keepPreviousData: false, ...opt });
}
