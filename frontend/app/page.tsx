"use client";

// Dashboard. Every number and line here comes from the API; where there is no endpoint, nothing is shown.

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { api, loadSession } from "@/lib/api";
import { friendlyMessage } from "@/lib/errors";
import { metricLabel, shortNumber, readableText } from "@/lib/format";
import { Chart } from "@/components/MonitoringPanel";
import BrainIllustration from "@/components/BrainIllustration";
import Icon, { type IconName } from "@/components/icons";
import { CardHeader, EmptyState, ErrorState, Loading, PageHeader, Stat } from "@/components/ui";

type Load<T> = { data?: T; error?: string };

function PatientFocus({ patients, alerts, isPatient }: { patients: any[]; alerts?: any[]; isPatient: boolean }) {
  const [id, setId] = useState("");
  const selected = patients.find((p) => p.id === id)
    ?? patients.find((p) => alerts?.some((a) => a.patient_id === p.id)) ?? patients[0];
  const [monitoring, setMonitoring] = useState<Load<any>>({});
  const [reports, setReports] = useState<Load<any[]>>({});

  const load = useCallback((pid: string, live: () => boolean) => {
    setMonitoring({});
    setReports({});
    api.getMonitoring(pid).then((d: any) => live() && setMonitoring({ data: d }))
      .catch((e: any) => live() && setMonitoring({ error: friendlyMessage(e.message) }));
    api.listReports(pid).then((d: any) => live() && setReports({ data: Array.isArray(d) ? d : [] }))
      .catch((e: any) => live() && setReports({ error: friendlyMessage(e.message) }));
  }, []);

  useEffect(() => {
    let live = true;
    load(selected.id, () => live);
    return () => { live = false; };
  }, [selected.id, load]);

  const series = monitoring.data?.series?.[0];
  const actions: [string, string, IconName][] = [
    ...(isPatient ? [] : [["Add patient", "/patients?new=1", "plus"] as [string, string, IconName]]),
    ["Upload report", `/patient/${selected.id}/reports`, "upload"],
    ["Assess symptoms", `/patient/${selected.id}/assessment`, "diagnostics"],
    ["Review alerts", "/notifications", "bell"],
    ["Open AI chat", `/patient/${selected.id}/chat`, "assistant"],
  ];

  return (
    <div className="space-y-4">
      <div className="card flex flex-wrap items-center gap-3 p-4">
        <label htmlFor="focus" className="text-sm font-semibold">Showing patient</label>
        <select id="focus" className="input min-w-[12rem]" value={selected.id} onChange={(e) => setId(e.target.value)}>
          {patients.map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}
        </select>
        <Link href={`/patient/${selected.id}`} className="link ml-auto text-sm">Open patient record &rarr;</Link>
      </div>

      <div className="space-y-4">
        <section className="card" aria-label="Longitudinal observations">
          <CardHeader title="Longitudinal observations" sub={series ? `${metricLabel(series.metric)} · ${series.points.length} readings` : selected.full_name}
            action={<Link href={`/patient/${selected.id}/longitudinal`} className="link text-xs">All trends</Link>} />
          {monitoring.error ? <ErrorState message={`Monitoring could not be loaded. ${monitoring.error}`} />
            : !monitoring.data ? <Loading />
            : !series ? <EmptyState icon="monitoring" title="No readings yet">Add a reading or a motor test to start a trend.</EmptyState>
            : (
              <>
                <Chart s={series} />
                <p className="mt-2 text-xs text-neuro-muted">
                  Purple: readings. Dotted: own baseline. Amber: straight-line trend. Red dot: a change was detected.{" "}
                  Latest {shortNumber(series.points[series.points.length - 1].value)} on {String(series.points[series.points.length - 1].at).slice(0, 10)}.
                  {series.recency?.overdue && <span className="text-neuro-warn"> No new reading for {series.recency.days_since_last} days.</span>}
                </p>
              </>
            )}
        </section>

        <section className="card" aria-label="Saved reports">
          <CardHeader title="Saved reports" sub={selected.full_name}
            action={<Link href={`/patient/${selected.id}/reports`} className="link text-xs">Upload</Link>} />
          {reports.error ? <ErrorState message={`Reports could not be loaded. ${reports.error}`} />
            : !reports.data ? <Loading />
            : !reports.data.length ? <EmptyState icon="records" title="No saved reports">Reports appear here after their values are checked and saved.</EmptyState>
            : (
              <div className="overflow-x-auto">
                <table className="data-table">
                  <thead><tr><th>Report date</th><th>File</th><th>Values</th></tr></thead>
                  <tbody>
                    {[...reports.data].sort((a, b) => String(b.report_date).localeCompare(String(a.report_date))).slice(0, 5).map((r, i) => (
                      <tr key={i}>
                        <td className="whitespace-nowrap">{r.report_date}</td>
                        <td className="break-all">{r.filename}</td>
                        <td className="tabular-nums">{r.values?.length ?? 0}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
        </section>
      </div>

      <section className="card" aria-label="Quick actions">
        <CardHeader title="Quick actions" sub={`Patient actions open ${selected.full_name}.`} />
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
          {actions.map(([label, href, icon]) => (
            <Link key={label} href={href} className="btn btn-soft flex-col py-3 text-center">
              <Icon name={icon} />{label}
            </Link>
          ))}
        </div>
      </section>
    </div>
  );
}

export default function DashboardPage() {
  const router = useRouter();
  const [patients, setPatients] = useState<Load<any[]>>({});
  const [alerts, setAlerts] = useState<Load<any[]>>({});
  const [ready, setReady] = useState(false);
  const [isPatient, setIsPatient] = useState(false);

  const load = useCallback(() => {
    setPatients({});
    setAlerts({});
    api.listPatients().then((d: any) => setPatients({ data: d })).catch((e: any) => setPatients({ error: friendlyMessage(e.message) }));
    api.listAlerts("open").then((d: any) => setAlerts({ data: Array.isArray(d) ? d : [] }))
      .catch((e: any) => setAlerts({ error: friendlyMessage(e.message) }));
  }, []);

  useEffect(() => {
    const { token, role } = loadSession();
    if (!token) return router.push("/login");
    if (role === "caregiver") return router.push("/caregiver");
    setIsPatient(role === "patient");
    setReady(true);
    load();
  }, [router, load]);

  if (!ready) return <Loading />;

  const count = (l: Load<any[]>, keep: (x: any) => boolean = () => true) => (l.error ? null : l.data?.filter(keep).length);
  const nameOf = (id: string) => patients.data?.find((p) => p.id === id)?.full_name ?? "Patient";

  return (
    <>
      <PageHeader title="Dashboard" subtitle={isPatient ? "Your record, open alerts and the latest recorded information." : "Your patients, open alerts and the latest recorded information."} />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_320px]">
        <div className="min-w-0 space-y-4">
          <div className="grid gap-4 lg:grid-cols-[minmax(0,5fr)_minmax(0,4fr)]">
            <BrainIllustration />
            <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-1">
              <Stat label="Patients" icon="patients" value={count(patients)} href="/patients" />
              <Stat label="Open alerts" icon="bell" tone="warn" value={count(alerts)} href="/notifications" />
              <Stat label="High or critical" icon="alert" tone="critical"
                value={count(alerts, (a) => a.severity === "high" || a.severity === "critical")} href="/notifications" />
            </div>
          </div>
          {patients.error ? <ErrorState message={`Patients could not be loaded. ${patients.error}`} onRetry={load} />
            : !patients.data ? <Loading label="Loading patients…" />
            : !patients.data.length ? (
              <div className="card">
                <EmptyState icon="patients" title="No patients yet"
                  action={<Link href="/patients?new=1" className="btn btn-primary">Add patient</Link>}>
                  Add a patient to start recording symptoms, reports and readings.
                </EmptyState>
              </div>
            ) : <PatientFocus patients={patients.data} alerts={alerts.data} isPatient={isPatient} />}
        </div>

        <aside className="card h-fit" aria-label="Alerts and follow-up">
          <CardHeader title="Alerts and follow-up" action={<Link href="/notifications" className="link text-xs">View all</Link>} />
          {alerts.error ? <ErrorState message={`Alerts could not be loaded. ${alerts.error}`} onRetry={load} />
            : !alerts.data ? <Loading />
            : !alerts.data.length ? <EmptyState icon="check" title="No open alerts">This covers recorded alerts only. It is not a check of anyone&apos;s health.</EmptyState>
            : (
              <ul className="space-y-2">
                {alerts.data.slice(0, 6).map((a) => (
                  <li key={a.id}>
                    <Link href={`/patient/${a.patient_id}`} className="row block hover:border-neuro-accent2">
                      <span className="flex items-center justify-between gap-2">
                        <span className="truncate text-sm font-semibold">{nameOf(a.patient_id)}</span>
                        <span className={`badge ${a.severity === "critical" ? "badge-critical" : a.severity === "high" ? "badge-high" : "badge-warn"}`}>{a.severity}</span>
                      </span>
                      <span className="mt-1 block text-xs text-neuro-muted">{readableText(a.reason)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
        </aside>
      </div>
    </>
  );
}
