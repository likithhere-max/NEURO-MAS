"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { visitTime } from "@/lib/visit";
import { usePatient } from "@/components/PatientContext";
import { PageHeader } from "@/components/ui";
import { AiStatusNote } from "@/components/AiStatusNote";

const SUGGESTIONS = [
  "Explain my last assessment in simple English", "Compare my last two assessments", "What information is still missing?",
  "What did the AI reviewer find?", "Have my symptoms changed?", "What did the monitoring agent observe?",
];

export default function ChatPage() {
  const { patientId, chatHistory, chatLoading, chatError, sendChatMessage, latestWorkflow, latestAssessment, assessments } = usePatient();
  const [input, setInput] = useState("");
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chatHistory, chatLoading]);

  async function send(text?: string) {
    const msg = (text ?? input).trim();
    if (!msg || chatLoading) return;
    setInput("");
    await sendChatMessage(msg);
  }

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_300px]">
      <div className="flex min-w-0 flex-col" style={{ minHeight: "60vh" }}>
      <PageHeader title="AI assistant" subtitle="Ask in your own words. It knows this patient's saved assessments, medicines and results." />
      <div className="mb-3"><AiStatusNote patientId={patientId} screen="chat" /></div>
      <div className="flex-1 space-y-3 overflow-y-auto card mb-3" style={{ minHeight: "40vh" }}>
        {chatError && <p role="alert" className="notice notice-critical">Earlier messages could not be loaded. {chatError}</p>}
        {chatHistory.length === 0 && (
          <div className="text-sm text-neuro-muted">
            <p className="text-base font-semibold text-neuro-text">What would you like to know?</p>
            <p className="mt-1">You can ask follow-up questions. It does not diagnose or prescribe.</p>
            <div className="flex flex-wrap gap-2 mt-3">
              {SUGGESTIONS.map((s) => (
                <button key={s} type="button" onClick={() => send(s)} className="text-sm border border-neuro-border rounded-full px-3 py-1.5 text-left hover:border-neuro-accent">
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}
        {chatHistory.map((m: any, i: number) => (
          <div key={i} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
            <div
              className={`max-w-[80%] rounded-2xl px-4 py-2.5 text-sm whitespace-pre-wrap ${
                m.role === "user" ? "bg-neuro-accent text-white" : m.is_emergency || m.failed ? "notice-critical border" : "bg-neuro-panel2 border border-neuro-border"
              }`}
            >
              {m.is_emergency && <strong className="mb-1 block">⚠ Possible emergency: seek immediate care.</strong>}
              {m.content}
              {m.citations?.length > 0 && (
                <span className="block mt-2 pt-2 border-t border-neuro-border text-xs text-neuro-muted">
                  Background sources:{" "}
                  {m.citations.map((c: any, k: number) => {
                    const earlier = m.citations.slice(0, k).filter((x: any) => x.condition === c.condition).length;
                    return <a key={c.source_url} href={c.source_url} target="_blank" rel="noreferrer" className="underline mr-2">{c.condition}{earlier ? ` (source ${earlier + 1})` : ""}</a>;
                  })}
                </span>
              )}
              {m.answer_source === "fixed_template" && !m.is_emergency && (
                <span className="mt-2 block text-xs text-neuro-muted">Answered from the record, without AI.</span>
              )}
            </div>
          </div>
        ))}
        {chatLoading && <div className="text-xs text-neuro-muted">Reading the record and writing an answer…</div>}
        <div ref={endRef} />
      </div>
      <div className="flex gap-2">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && send()}
          placeholder="Ask about your assessment…"
          aria-label="Your question"
          className="flex-1 input"
        />
        <button onClick={() => send()} disabled={chatLoading || !input.trim()} className="btn btn-primary">
          Send
        </button>
      </div>
      </div>
      <aside className="card h-fit text-sm" aria-label="What the assistant can draw on">
        <h2 className="card-title mb-2">Evidence and context</h2>
        {latestWorkflow ? (
          <dl className="space-y-3">
            <div>
              <dt className="field-label">Latest assessment</dt>
              <dd>{latestAssessment ? visitTime(latestAssessment) || "Recorded" : "Recorded"}</dd>
            </div>
            <div>
              <dt className="field-label">Saved assessments</dt>
              <dd>{assessments.length}</dd>
            </div>
            <div>
              <dt className="field-label">Knowledge base entries cited</dt>
              <dd>{latestWorkflow.agent_results?.knowledge_agent?.raw_payload?.citations?.length ?? 0}</dd>
            </div>
          </dl>
        ) : (
          <p className="text-neuro-muted">No assessment yet, so answers can only be general.</p>
        )}
        <Link href={`/patient/${patientId}/evidence`} className="link mt-3 inline-block text-xs">See the sources</Link>
        <p className="mt-3 text-xs text-neuro-muted">Answers are not a clinician&apos;s advice. In an emergency, call your local emergency number.</p>
      </aside>
    </div>
  );
}
