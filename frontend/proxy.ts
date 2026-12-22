import { NextResponse, type NextRequest } from "next/server";
import { COOKIE, password, same, token } from "@/lib/auth";

/** Optional password gate. With ATLAS_PASSWORD unset, the app is open to anyone who can reach it. */
export function proxy(req: NextRequest) {
  if (!password() && process.env.ATLAS_REQUIRE_PASSWORD === "true")
    return new NextResponse("ATLAS is locked because no password is set. Add ATLAS_PASSWORD in your hosting settings, then redeploy.", { status: req.nextUrl.pathname === "/login" ? 200 : 503 });
  if (!password() || req.nextUrl.pathname === "/login") return NextResponse.next();
  if (same(req.cookies.get(COOKIE)?.value ?? "", token())) return NextResponse.next();
  if (req.nextUrl.pathname.startsWith("/api/")) return NextResponse.json({ error: "Sign in to continue." }, { status: 401 });
  // Behind a host's proxy req.url holds the internal address, so rebuild the public one.
  const h = req.headers, host = h.get("x-forwarded-host") ?? h.get("host") ?? req.nextUrl.host;
  const proto = (h.get("x-forwarded-proto") ?? req.nextUrl.protocol.replace(":", "")).split(",")[0].trim();
  return NextResponse.redirect(`${proto}://${host}/login`);
}
export const config = { matcher: ["/((?!_next/|icon.svg).*)"] };
