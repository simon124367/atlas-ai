"use client";
import { RefreshCw } from "lucide-react";
import { useState } from "react";
import { FeedStatus, StoryRow } from "@/components/news";
import { Empty, FailOf, Page, Panel, Skel, cx } from "@/components/ui";
import { useApi } from "@/lib/api";
import type { NewsFeed } from "@/lib/types";

export default function News() {
  const [cat, setCat] = useState(""), [multi, setMulti] = useState(false);
  const all = useApi<NewsFeed>("/news", { refreshInterval: 600000 }), one = useApi<NewsFeed>(cat ? `/news?category=${cat}` : null), q = cat ? one : all;
  const list = q.data?.stories.filter((s) => !multi || s.official || s.independent_count > 1);
  return (
    <Page title="Market news" sub="Articles about the same event are grouped into one story, so repeats don't look like extra confirmation." action={<button className="btn" onClick={() => q.mutate()} disabled={q.isValidating}><RefreshCw className={cx("size-3.5", q.isValidating && "animate-spin")} />Refresh</button>}>
      <div className="grid gap-4 lg:grid-cols-[210px_minmax(0,1fr)]">
        <nav aria-label="Topics" className="flex gap-1 overflow-x-auto lg:sticky lg:top-20 lg:flex-col lg:self-start">{[["", "All stories"], ...Object.entries(all.data?.categories ?? {})].map(([k, l]) => <button key={k} onClick={() => setCat(k)} aria-current={cat === k} className={cx("flex items-center justify-between gap-2 whitespace-nowrap rounded-md px-2.5 py-1.5 text-left", cat === k ? "bg-raised font-medium" : "text-soft hover:text-ink")}>{l}<span className="num text-xs text-faint">{k ? all.data?.counts?.[k] ?? 0 : all.data?.total}</span></button>)}
          <label className="flex items-center gap-2 whitespace-nowrap px-2.5 py-2 text-[13px] text-soft lg:mt-2 lg:whitespace-normal lg:border-t lg:border-line lg:pt-3"><input type="checkbox" className="accent-accent" checked={multi} onChange={(e) => setMulti(e.target.checked)} />Only official or independently confirmed</label></nav>
        <Panel>{q.error ? <FailOf e={q.error} retry={() => q.mutate()} /> : !list ? <Skel rows={14} /> : <>{list.length ? <ul className="-mt-3.5 divide-y divide-line">{list.map((s) => <StoryRow key={s.id} s={s} />)}</ul> : <Empty title="No stories match right now">Try another topic or turn off the filter.</Empty>}<FeedStatus f={q.data!} /></>}</Panel>
      </div>
    </Page>
  );
}
