"use client";

// Charts and statistics come from GET /patients/{id}/monitoring; nothing is recomputed here.

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { friendlyMessage } from "@/lib/errors";
import { metricLabel, shortNumber } from "@/lib/format";
import ResearchPanel from "@/components/ResearchPanel";

type Pt = { at: string; value: number };

/** A projection is drawn only if, on this patient's past readings, it was not worse than assuming no change. */
const projectionUnreliable = (s: any) => s.forecast_check?.status === "assessed" && !s.forecast_check.better_than_no_change;

export function Chart({ s }: { s: any }) {
  const W = 640, H = 200, P = 12;
  const pts: Pt[] = s.points;
  const f = s.forecast.status === "projected" && !projectionUnreliable(s) ? s.forecast : null;
  const xs = [...pts.map((p) => Date.parse(p.at)), ...(f ? [Date.parse(f.at)] : [])];
  const ys = [...pts.map((p) => p.value), ...(f ? [f.low, f.high] : []), ...(s.baseline != null ? [s.baseline] : []),
              ...(s.trend_line ?? []).map((p: Pt) => p.value)];
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const X = (t: string) => P + ((Date.parse(t) - x0) / (x1 - x0 || 1)) * (W - 2 * P);
  const Y = (v: number) => H - P - ((v - y0) / (y1 - y0 || 1)) * (H - 2 * P);
  const last = pts[pts.length - 1];
  const readings = pts.map((p) => p.value);
  const day = (t: number) => new Date(t).toISOString().slice(0, 10);
  // Labels are HTML, not SVG text, so they stay readable when the drawing shrinks to phone width.
  return (
    <div>
    <p className="flex justify-between text-xs text-neuro-muted">
      <span>Highest reading {shortNumber(Math.max(...readings))}</span><span>Lowest {shortNumber(Math.min(...readings))}</span>
    </p>
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={`${metricLabel(s.metric)} over time`}>
      {s.baseline != null && (
        <line x1={P} x2={W - P} y1={Y(s.baseline)} y2={Y(s.baseline)} stroke="#8F8BA8" strokeDasharray="3 4" />
      )}
      {s.trend_line && (
        <line x1={X(s.trend_line[0].at)} y1={Y(s.trend_line[0].value)} x2={X(s.trend_line[1].at)} y2={Y(s.trend_line[1].value)}
              stroke="#B7791F" strokeWidth={1.5} />
      )}
      <polyline fill="none" stroke="#6955B9" strokeWidth={2} points={pts.map((p) => `${X(p.at)},${Y(p.value)}`).join(" ")} />
      {pts.map((p, i) => (
        <circle key={i} cx={X(p.at)} cy={Y(p.value)} r={s.change_points.includes(i) ? 6 : 3}
                fill={s.change_points.includes(i) ? "#A32B38" : "#6955B9"}>
          <title>{`${p.at.slice(0, 10)}: ${shortNumber(p.value)}`}</title>
        </circle>
      ))}
      {f && (
        <g stroke="#8F8BA8">
          <line x1={X(last.at)} y1={Y(last.value)} x2={X(f.at)} y2={Y(f.value)} strokeDasharray="5 4" />
          <line x1={X(f.at)} x2={X(f.at)} y1={Y(f.low)} y2={Y(f.high)} strokeWidth={3} />
        </g>
      )}
    </svg>
    <p className="flex justify-between text-xs text-neuro-muted"><span>{day(x0)}</span><span>{day(x1)}</span></p>
    </div>
  );
}

export default function MonitoringPanel({ patientId }: { patientId: string }) {
  const [data, setData] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [metric, setMetric] = useState("");
  const [start, setStart] = useState("");
  const [response, setResponse] = useState<any | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let live = true;
    setError(null);
    api.getMonitoring(patientId)
      .then((d: any) => live && setData(d))
      .catch((e: any) => live && setError(friendlyMessage(e.message)));
    return () => { live = false; };
  }, [patientId, version]);

  async function compare(e: React.FormEvent) {
    e.preventDefault();
    setResponse(null);
    setError(null);
    try {
      setResponse(await api.getMedicationResponse(patientId, metric || data.series[0].metric, start));
    } catch (err: any) {
      setError(friendlyMessage(err.message));
    }
  }

  if (error && !data) return <div className="card text-sm text-neuro-critical">{error}</div>;
  if (!data) return <div className="card text-sm text-neuro-muted">Loading monitoring…</div>;
  if (!data.series.length) return <div className="card text-sm text-neuro-muted">No readings yet, so there is nothing to chart.</div>;
  const mv = data.multivariate;

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h2 className="font-semibold">Trends</h2>
        <button className="text-sm text-neuro-accent" onClick={() => setVersion(version + 1)}>Refresh</button>
      </div>
      <div className="card text-sm">
        <p className="font-medium">Unusual combination check (Isolation Forest)</p>
        {mv.status === "abstained" ? (
          <p className="text-neuro-muted">Not run: {mv.reason}.</p>
        ) : (
          <p>
            <span className={`badge ${mv.is_unusual ? "badge-warn" : "badge-ok"}`}>{mv.is_unusual ? "Unusual" : "Typical"}</span>{" "}
            {mv.latest_day}, compared with {mv.days_used - 1} earlier days across {mv.features.map(metricLabel).join(", ")}.
          </p>
        )}
      </div>
      {data.model_estimates?.map((m: any) => (
        <div key={m.kind} className="card text-sm">
          <p className="font-medium">Research {m.kind} model (not clinically validated)</p>
          <p className="text-neuro-muted">
            {m.status === "predicted"
              ? `Estimate ${Math.round(m.probability * 100)}% (range ${Math.round(m.range_5_95[0] * 100)}–${Math.round(m.range_5_95[1] * 100)}%).`
              : `No estimate: ${String(m.reason).replace(/_/g, " ")}.`}
          </p>
        </div>
      ))}
      {data.series.map((s: any) => (
        <div key={s.metric} className="card">
          <div className="flex justify-between text-sm mb-1">
            <h3 className="font-semibold">{metricLabel(s.metric)}</h3>
            <span className={`badge ${s.deteriorating ? "badge-high" : s.signals.length ? "badge-warn" : "badge-info"}`}>
              {s.deteriorating ? "Worsening signal" : s.signals.length ? "Change signal" : "No signal"}
            </span>
          </div>
          <Chart s={s} />
          <p className="text-xs text-neuro-muted">
            Purple: readings. Dotted: the patient&apos;s own baseline. Amber: trend.
            {projectionUnreliable(s)
              ? ` No projection drawn: checked on ${s.forecast_check.checks} past readings, a straight line was no better than assuming no change.`
              : s.forecast.status === "projected"
                ? ` Dashed: straight-line projection ${Math.round(s.forecast.horizon_days)} days ahead.`
                : ` No projection: ${s.forecast.reason}.`}
            {s.clinical_meaning === "meaningful_worsening"
              ? " Worsening beyond a clinician-approved threshold."
              : " Clinical importance not established: no clinician-approved threshold has been crossed."}
            {s.forecast_check?.status === "assessed" && !projectionUnreliable(s) &&
              ` Forecast checked on ${s.forecast_check.checks} past readings: closer than assuming no change.`}
            {s.recency?.overdue && <span className="text-neuro-warn"> No new reading for {s.recency.days_since_last} days.</span>}
          </p>
        </div>
      ))}
      <ResearchPanel patientId={patientId} part="series" />
      <form onSubmit={compare} className="card text-sm space-y-2">
        <p className="font-medium">Before and after a medicine started</p>
        <div className="flex flex-wrap gap-2 items-center">
          <select aria-label="Measurement" value={metric} onChange={(e) => setMetric(e.target.value)}
                  className="input">
            {data.series.map((s: any) => <option key={s.metric} value={s.metric}>{metricLabel(s.metric)}</option>)}
          </select>
          <input type="date" aria-label="Medicine start date" required value={start} onChange={(e) => setStart(e.target.value)}
                 className="input" />
          <button className="btn btn-primary">Compare</button>
        </div>
        {error && <p className="text-neuro-critical">{error}</p>}
        {response && (response.status === "abstained" ? (
          <p className="text-neuro-muted">Not compared: {response.reason}.</p>
        ) : (
          <div>
            <p>
              Median {response.median_before} → {response.median_after} (difference {Number(response.difference.toFixed(3))},
              95% interval {response.ci95.map((x: number) => Number(x.toFixed(3))).join(" to ")}):{" "}
              <b>{response.direction.replace(/_/g, " ")}</b>.
            </p>
            <p className="text-xs text-neuro-muted">{response.limitations.join(" ")}</p>
          </div>
        ))}
      </form>
    </div>
  );
}
