"use client";
import { useState } from "react";
import { PaperRecord } from "@/components/paper-record";
import { SignalRecord } from "@/components/signal-record";
import { Page, Tabs } from "@/components/ui";

export default function TrackRecord() {
  const [tab, setTab] = useState<"app" | "you">("app");
  return <Page title="Track record" sub="What following every ATLAS signal would have returned, and how your own paper trades did." action={<Tabs label="Whose trades" value={tab} onChange={setTab} items={[["app", "App signals"], ["you", "Your paper trades"]]} />}>{tab === "app" ? <SignalRecord /> : <PaperRecord />}</Page>;
}
