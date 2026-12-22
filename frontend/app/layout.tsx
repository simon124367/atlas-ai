import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import { Shell } from "@/components/shell";
import "./globals.css";

export const metadata: Metadata = { title: { default: "ATLAS AI", template: "%s | ATLAS AI" }, description: "Multi-source investing research with a source behind every figure." };
export const viewport: Viewport = { themeColor: "#121315", width: "device-width", initialScale: 1 };
export default function Root({ children }: { children: ReactNode }) {
  return <html lang="en"><body><Shell>{children}</Shell></body></html>;
}
