"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { friendlyMessage } from "@/lib/errors";
import { PageHeader } from "@/components/ui";

export default function CohortPage() {
  const [data, setData] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.getClusters().then(setData).catch((e: any) => setError(friendlyMessage(e.message)));
  }, []);

  return (
    <div className="max-w-3xl space-y-4">
      <PageHeader title="Patient groups" subtitle="Exploratory grouping of your own patients. Not a diagnosis or a disease subtype." />
      {error && <p role="alert" className="text-sm text-neuro-critical">{error}</p>}
      {!data && !error && <p className="text-sm text-neuro-muted">Loading…</p>}
      {data?.status === "abstained" && <p className="card text-sm">Not grouped: {data.reason}.</p>}
      {data?.status === "assessed" && (
        <>
          <p className="text-sm">{data.k} groups. Separation (silhouette) {data.silhouette}; stability {data.stability_ari ?? "n/a"}.</p>
          {data.groups.map((g: any) => (
            <div key={g.group} className="card text-sm space-y-1">
              <p className="font-medium">Group {g.group} ({g.size} patients)</p>
              <ul className="text-neuro-muted">
                {g.description.map((d: any) => (
                  <li key={d.feature}>{d.feature}: {d.direction} (group median {d.group_median}, all patients {d.cohort_median})</li>
                ))}
              </ul>
              <p>{g.patients.map((p: any) => <Link key={p.id} className="underline mr-2" href={`/patient/${p.id}`}>{p.name}</Link>)}</p>
            </div>
          ))}
        </>
      )}
    </div>
  );
}
