import type { NextRequest } from "next/server";

export const dynamic = "force-dynamic";
// Hosts often give an internal address as "name:port", without the scheme.
const raw = process.env.ATLAS_API_URL ?? "127.0.0.1:8000";
const API = /^https?:/.test(raw) ? raw : `http://${raw}`;

/** The browser only ever talks to this server. API keys and the internal token never reach it. */
async function forward(req: NextRequest) {
  const site = req.headers.get("sec-fetch-site");
  if (req.method !== "GET" && site && site !== "same-origin" && site !== "none")
    return Response.json({ error: "Cross-site requests are not allowed." }, { status: 403 });
  const headers = new Headers({ accept: req.headers.get("accept") ?? "*/*" });
  const type = req.headers.get("content-type");
  if (type) headers.set("content-type", type);
  if (process.env.ATLAS_INTERNAL_TOKEN) headers.set("x-atlas-token", process.env.ATLAS_INTERNAL_TOKEN);
  try {
    const r = await fetch(API + req.nextUrl.pathname + req.nextUrl.search, {
      method: req.method, headers, cache: "no-store", redirect: "manual",
      body: req.method === "GET" ? undefined : await req.text() || undefined,
    });
    const out = new Headers({ "cache-control": "no-store" });
    for (const h of ["content-type", "content-disposition", "x-accel-buffering"]) if (r.headers.get(h)) out.set(h, r.headers.get(h)!);
    return new Response(r.body, { status: r.status, headers: out });
  } catch {
    return Response.json({ error: "The ATLAS data server isn't running.", fix: "Start the backend, then reload this page." }, { status: 502 });
  }
}
export { forward as GET, forward as POST, forward as PUT, forward as PATCH, forward as DELETE };
