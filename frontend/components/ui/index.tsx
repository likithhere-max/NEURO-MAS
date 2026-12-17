// Shared building blocks. Every page uses these so headings, empty, loading and failure states look and read alike.
import Link from "next/link";
import Icon, { type IconName } from "@/components/icons";

export function PageHeader({ title, subtitle, actions }: { title: React.ReactNode; subtitle?: React.ReactNode; actions?: React.ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        <h1>{title}</h1>
        {subtitle && <p className="mt-1 max-w-2xl text-sm text-neuro-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

export function CardHeader({ title, sub, action }: { title: string; sub?: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
      <div>
        <h2 className="card-title">{title}</h2>
        {sub && <p className="card-sub mt-0.5">{sub}</p>}
      </div>
      {action}
    </div>
  );
}

const TILE: Record<string, string> = {
  lav: "bg-neuro-lav text-neuro-accentdark",
  mint: "bg-neuro-mint text-neuro-ok",
  teal: "bg-neuro-tealbg text-neuro-teal",
  warn: "bg-neuro-warnbg text-neuro-warn",
  critical: "bg-neuro-criticalbg text-neuro-critical",
};

/** A number from the API. `value` undefined means it is still loading; null means it could not be loaded. */
export function Stat({ label, value, icon, tone = "lav", hint, href }: {
  label: string; value: React.ReactNode; icon: IconName; tone?: keyof typeof TILE; hint?: string; href?: string;
}) {
  const body = (
    <>
      <span className={`flex h-10 w-10 items-center justify-center rounded-xl ${TILE[tone]}`}><Icon name={icon} /></span>
      <span className="min-w-0">
        <span className="block text-xs font-medium text-neuro-muted">{label}</span>
        <span className="block text-2xl font-semibold leading-tight tabular-nums">
          {value === undefined ? "…" : value === null ? <span className="text-sm text-neuro-critical">Unavailable</span> : value}
        </span>
        {hint && <span className="block text-xs text-neuro-muted">{hint}</span>}
      </span>
    </>
  );
  return href
    ? <Link href={href} className="card flex items-center gap-3 p-4 hover:border-neuro-accent2">{body}</Link>
    : <div className="card flex items-center gap-3 p-4">{body}</div>;
}

export function EmptyState({ title, children, action, icon = "info" }: {
  title: string; children?: React.ReactNode; action?: React.ReactNode; icon?: IconName;
}) {
  return (
    <div className="flex flex-col items-center px-4 py-8 text-center">
      <span className="mb-3 flex h-11 w-11 items-center justify-center rounded-full bg-neuro-lav text-neuro-accentdark"><Icon name={icon} /></span>
      <p className="font-semibold">{title}</p>
      {children && <div className="mt-1 max-w-md text-sm text-neuro-muted">{children}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

/** Something could not be loaded. Never to be confused with "there is nothing". */
export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="notice notice-critical flex flex-wrap items-center justify-between gap-3">
      <span className="flex items-start gap-2"><Icon name="alert" /> <span>{message}</span></span>
      {onRetry && <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>Try again</button>}
    </div>
  );
}

export function Loading({ label = "Loading…", lines = 3 }: { label?: string; lines?: number }) {
  return (
    <div role="status" className="space-y-2">
      <span className="text-sm text-neuro-muted">{label}</span>
      {Array.from({ length: lines }, (_, i) => (
        <div key={i} className="h-3 animate-pulse rounded-full bg-neuro-lav" style={{ width: `${90 - i * 18}%` }} />
      ))}
    </div>
  );
}

export function Avatar({ name, size = "md" }: { name: string; size?: "sm" | "md" | "lg" }) {
  const initials = (name || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join("");
  const box = size === "lg" ? "h-14 w-14 text-lg" : size === "sm" ? "h-8 w-8 text-xs" : "h-10 w-10 text-sm";
  return (
    <span aria-hidden="true" className={`flex shrink-0 items-center justify-center rounded-full bg-neuro-lav font-semibold text-neuro-accentdark ${box}`}>
      {initials}
    </span>
  );
}
