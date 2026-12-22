"use client";

// Not shown to patients since 23 Dec 2026 (owner request): the page now opens the overview. The measurements, their
// addresses on the server and the Monitoring agent are unchanged; this screen is kept so it can be switched back on.

// Motor and voice recordings. Signals are analysed by the backend; recordings are not stored.

import { useRef, useState } from "react";
import { usePatient } from "@/components/PatientContext";
import { PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import { friendlyMessage, parseApiError } from "@/lib/errors";
import { encodeWav, parseMotionCsv } from "@/lib/capture";

const btn = "btn btn-primary";

function Result({ r }: { r: any }) {
  if (!r) return null;
  if (r.error) return <p role="alert" className="text-sm text-neuro-critical">{r.error}</p>;
  if (r.status === "abstained") return <p className="text-sm text-neuro-warn">Not measured: {r.reason}.</p>;
  return (
    <div className="text-sm">
      <ul>{Object.entries(r.metrics).map(([k, v]) => <li key={k}>{k}: <b>{String(v)}</b></li>)}</ul>
      {r.quality?.level === "limited" && <p className="text-xs text-neuro-warn">Read with caution: {r.quality.notes.join("; ")}.</p>}
      <p className="text-xs text-neuro-muted">{r.saved ? "Saved to this patient's trends. " : "Not saved. "}{r.disclaimer}</p>
    </div>
  );
}

export default function TestsPage() {
  const { patientId, refreshAll } = usePatient();
  const [save, setSave] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [out, setOut] = useState<Record<string, any>>({});
  const [distance, setDistance] = useState("");
  const canvas = useRef<HTMLCanvasElement>(null);
  const points = useRef<number[][]>([]);
  const drawing = useRef(false);

  async function run(key: string, work: () => Promise<any>) {
    setOut((o) => ({ ...o, [key]: null }));
    try {
      const r = await work();
      setOut((o) => ({ ...o, [key]: r }));
      if (r.saved) refreshAll();
    } catch (e: any) {
      const { status, detail } = parseApiError(e.message);
      const error = status === null && e.message ? e.message : detail && [413, 422].includes(status ?? 0) ? detail : friendlyMessage(e.message);
      setOut((o) => ({ ...o, [key]: { error } }));
    } finally {
      setBusy(null);
    }
  }

  function motionPayload(kind: "tremor" | "gait", data: { t: number[]; xyz: number[][] }) {
    return api.analyzeMotion(patientId, kind, { ...data, save, ...(kind === "gait" && distance ? { distance_m: Number(distance) } : {}) });
  }

  async function record(kind: "tremor" | "gait") {
    setBusy(kind);
    await run(kind, async () => {
      const M = (window as any).DeviceMotionEvent;
      if (!M) throw new Error("This device has no motion sensor. Open the site on a phone, or upload a sensor CSV file.");
      if (M.requestPermission && (await M.requestPermission()) !== "granted") throw new Error("Motion permission was not given.");
      const data = { t: [] as number[], xyz: [] as number[][] };
      const on = (e: DeviceMotionEvent) => {
        const a = e.accelerationIncludingGravity;
        if (a?.x != null && a.y != null && a.z != null) {
          data.t.push(e.timeStamp / 1000);
          data.xyz.push([a.x, a.y, a.z]);
        }
      };
      window.addEventListener("devicemotion", on);
      await new Promise((r) => setTimeout(r, kind === "tremor" ? 12000 : 22000));
      window.removeEventListener("devicemotion", on);
      if (data.t.length < 10) throw new Error("No motion readings arrived. Use a phone, or upload a sensor CSV file.");
      return motionPayload(kind, data);
    });
  }

  async function fromCsv(kind: "tremor" | "gait", file?: File) {
    if (!file) return;
    setBusy(kind);
    await run(kind, async () => {
      const data = parseMotionCsv(await file.text());
      if (data.t.length < 10 || data.t.length > 20000) throw new Error("The CSV needs 10 to 20000 rows of time,x,y,z (time in seconds).");
      return motionPayload(kind, data);
    });
  }

  async function recordVoice() {
    setBusy("voice");
    await run("voice", async () => {
      let stream: MediaStream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
      } catch {
        throw new Error("The microphone could not be used. Allow microphone access and try again.");
      }
      const ctx = new AudioContext();
      const chunks: Float32Array[] = [];
      const node = ctx.createScriptProcessor(4096, 1, 1);
      node.onaudioprocess = (e) => chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
      ctx.createMediaStreamSource(stream).connect(node);
      node.connect(ctx.destination);
      await new Promise((r) => setTimeout(r, 5000));
      node.disconnect();
      stream.getTracks().forEach((t) => t.stop());
      const rate = ctx.sampleRate;
      await ctx.close();
      const all = new Float32Array(chunks.reduce((n, c) => n + c.length, 0));
      chunks.reduce((at, c) => (all.set(c, at), at + c.length), 0);
      return api.analyzeVoice(patientId, new Blob([encodeWav(all, rate)], { type: "audio/wav" }), save);
    });
  }

  function addPoint(e: React.PointerEvent<HTMLCanvasElement>) {
    const c = canvas.current!;
    const box = c.getBoundingClientRect();
    const x = ((e.clientX - box.left) * c.width) / box.width;
    const y = ((e.clientY - box.top) * c.height) / box.height;
    const g = c.getContext("2d")!;
    const prev = points.current[points.current.length - 1];
    if (prev) {
      g.strokeStyle = "#6955B9"; g.lineWidth = 3; g.beginPath(); g.moveTo(prev[0], prev[1]); g.lineTo(x, y); g.stroke();
    }
    points.current.push([x, y, e.timeStamp / 1000]);
  }

  function clear() {
    points.current = [];
    canvas.current?.getContext("2d")?.clearRect(0, 0, 500, 500);
    setOut((o) => ({ ...o, spiral: null }));
  }

  const csv = (kind: "tremor" | "gait") => (
    <label className="block text-xs text-neuro-muted">
      or upload a sensor CSV (time,x,y,z){" "}
      <input type="file" accept=".csv,text/csv" disabled={busy !== null} onChange={(e) => fromCsv(kind, e.target.files?.[0])} />
    </label>
  );

  return (
    <div className="grid max-w-5xl items-start gap-4 md:grid-cols-2">
      <div className="md:col-span-2">
        <PageHeader title="Motor and voice tests" subtitle="Research measurements, not a diagnosis. Compare results only from the same device." />
        <label className="text-sm"><input type="checkbox" checked={save} onChange={(e) => setSave(e.target.checked)} /> Save results to trends</label>
      </div>
      <div className="card space-y-2">
        <h2 className="card-title flex items-center gap-2">Tremor <span className="badge badge-warn">Research only</span></h2>
        <p className="text-sm text-neuro-muted">Hold the phone still with your arm stretched out. Records 12 seconds.</p>
        <button className={btn} disabled={busy !== null} onClick={() => record("tremor")}>{busy === "tremor" ? "Recording…" : "Start"}</button>
        {csv("tremor")}
        <Result r={out.tremor} />
      </div>
      <div className="card space-y-2">
        <h2 className="card-title flex items-center gap-2">Walking <span className="badge badge-warn">Research only</span></h2>
        <p className="text-sm text-neuro-muted">Phone in a trouser pocket, walk normally. Records 22 seconds.</p>
        <label className="text-sm block">Distance walked in metres (optional){" "}
          <input inputMode="decimal" value={distance} onChange={(e) => setDistance(e.target.value)} className="w-20 input" />
        </label>
        <button className={btn} disabled={busy !== null} onClick={() => record("gait")}>{busy === "gait" ? "Recording…" : "Start"}</button>
        {csv("gait")}
        <Result r={out.gait} />
      </div>
      <div className="card space-y-2">
        <h2 className="card-title flex items-center gap-2">Voice <span className="badge badge-warn">Research only</span></h2>
        <p className="text-sm text-neuro-muted">Say a steady “aaah” in a quiet room. Records 5 seconds.</p>
        <button className={btn} disabled={busy !== null} onClick={recordVoice}>{busy === "voice" ? "Recording…" : "Record"}</button>
        <Result r={out.voice} />
      </div>
      <div className="card space-y-2">
        <h2 className="card-title flex items-center gap-2">Spiral drawing <span className="badge badge-warn">Research only</span></h2>
        <p className="text-sm text-neuro-muted">Start at the dot and draw a spiral outwards (3 turns) without lifting.</p>
        <div className="relative w-full max-w-sm">
          <span aria-hidden="true" className="pointer-events-none absolute left-1/2 top-1/2 h-2 w-2 -translate-x-1/2 -translate-y-1/2 rounded-full bg-neuro-warn" />
          <canvas ref={canvas} width={500} height={500} aria-label="Spiral drawing area"
                  className="w-full touch-none rounded-lg border border-neuro-border bg-neuro-panel2"
                  onPointerDown={(e) => { clear(); drawing.current = true; e.currentTarget.setPointerCapture(e.pointerId); addPoint(e); }}
                  onPointerMove={(e) => drawing.current && addPoint(e)}
                  onPointerUp={() => (drawing.current = false)} />
        </div>
        <button className={btn} disabled={busy !== null}
                onClick={() => {
                  if (points.current.length < 2) return setOut((o) => ({ ...o, spiral: { error: "Draw the spiral first, then press Analyse." } }));
                  setBusy("spiral");
                  run("spiral", () => api.analyzeSpiral(patientId, { points: points.current, save }));
                }}>
          Analyse
        </button>{" "}
        <button className="text-sm text-neuro-muted" onClick={clear}>Clear</button>
        <Result r={out.spiral} />
      </div>
    </div>
  );
}
