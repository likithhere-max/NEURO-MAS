"use client";

import { describeEvent, type TimelineEvent } from "@/lib/timeline";

const DOT = { info: "bg-neuro-accent", warn: "bg-neuro-warn", critical: "bg-neuro-critical" };

export default function TimelinePanel({ events }: { events: TimelineEvent[] }) {
  return (
    <div className="card">
      <h2 className="font-semibold mb-3">Workflow Timeline</h2>
      {(!events || events.length === 0) && <div className="text-sm text-neuro-muted">No events yet.</div>}
      <ol className="relative border-l border-neuro-border ml-2 space-y-4">
        {events?.map((e, i) => {
          const d = describeEvent(e);
          const when = e.timestamp ? new Date(e.timestamp) : null;
          return (
            <li key={i} className="ml-4">
              <div className={`absolute -ml-[21px] mt-1.5 h-2 w-2 rounded-full ${DOT[d.tone]}`} />
              {when && !Number.isNaN(when.getTime()) && (
                <div className="text-xs text-neuro-muted">{when.toLocaleString()}</div>
              )}
              <div className={`text-sm font-medium ${d.tone === "critical" ? "text-neuro-critical" : ""}`}>{d.title}</div>
              {d.lines.map((line, j) => <div key={j} className="text-xs text-neuro-muted mt-0.5 break-words">{line}</div>)}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
