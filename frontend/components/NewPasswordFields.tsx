"use client";

export const MIN_PASSWORD = 10;
export const inputClass = "w-full input";

export default function NewPasswordFields({ value, again, onValue, onAgain }: {
  value: string; again: string; onValue: (v: string) => void; onAgain: (v: string) => void;
}) {
  return (
    <>
      <input className={inputClass} type="password" aria-label="New password" placeholder={`New password (at least ${MIN_PASSWORD} characters)`}
        autoComplete="new-password" required minLength={MIN_PASSWORD} maxLength={128} value={value} onChange={(e) => onValue(e.target.value)} />
      <input className={inputClass} type="password" aria-label="Repeat new password" placeholder="Repeat new password"
        autoComplete="new-password" required value={again} onChange={(e) => onAgain(e.target.value)} />
    </>
  );
}
