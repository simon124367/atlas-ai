import { createHmac, timingSafeEqual } from "node:crypto";

export const COOKIE = "atlas_session";
export const password = () => process.env.ATLAS_PASSWORD ?? "";
/** The cookie proves knowledge of the password without containing it. */
export const token = () => createHmac("sha256", password()).update("atlas-session-v1").digest("hex");
export function same(a: string, b: string) {
  const h = (s: string) => createHmac("sha256", "cmp").update(s).digest();
  return timingSafeEqual(h(a), h(b));
}
