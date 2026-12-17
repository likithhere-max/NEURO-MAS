// Split screen for signing in and password recovery.
import { Brand } from "@/components/AppShell";
import Icon from "@/components/icons";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid min-h-screen lg:grid-cols-2">
      <section className="hidden flex-col justify-between bg-gradient-to-br from-neuro-lav via-neuro-lav to-neuro-mint p-12 lg:flex">
        <Brand />
        <div>
          <svg viewBox="0 0 360 180" className="mb-8 w-full max-w-md" aria-hidden="true">
            <g stroke="#8875D8" strokeOpacity="0.4" strokeWidth="1.5" fill="none">
              <path d="M20 120 90 60l70 40 80-70 90 60M20 120l140-20 90 50 80-60M90 60l160 90" />
            </g>
            {[[20, 120, 9], [90, 60, 13], [160, 100, 10], [240, 30, 8], [250, 150, 11], [330, 90, 12]].map(([x, y, r], i) => (
              <circle key={i} cx={x} cy={y} r={r} fill={i % 3 === 2 ? "#4B9B7B" : "#8875D8"} />
            ))}
          </svg>
          <p className="max-w-md text-3xl font-semibold leading-tight tracking-tight">A clearer view of every patient&apos;s journey.</p>
          <p className="mt-3 max-w-md text-sm text-neuro-muted">
            Symptoms, reports and readings in one place, with rule-based safety checks and labelled research outputs.
          </p>
        </div>
        <p className="text-xs text-neuro-muted">A prototype for decision support. Not a diagnostic device.</p>
      </section>
      <section className="flex flex-col items-center justify-center px-4 py-10">
        <div className="mb-6 lg:hidden"><Brand /></div>
        <div className="w-full max-w-md">{children}</div>
        <p className="mt-6 flex items-center gap-2 text-xs text-neuro-muted">
          <Icon name="shield" className="h-4 w-4" /> Protected access · role-based permissions
        </p>
      </section>
    </div>
  );
}
