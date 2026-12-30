"use client";
import { X } from "lucide-react";
import { type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes, useEffect, useId, useRef } from "react";

const cx = (...parts: (string | false | undefined)[]) => parts.filter(Boolean).join(" ");

export function Page({ title, about, actions, children }: { title: string; about?: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <div className="mx-auto w-full max-w-6xl px-4 py-6 md:px-8">
      <header className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
          {about && <p className="mt-1 max-w-2xl text-muted">{about}</p>}
        </div>
        {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
      </header>
      {children}
    </div>
  );
}

export function Card({ title, actions, children, className }: { title?: string; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cx("rounded-lg border border-line bg-surface p-5", className)}>
      {(title || actions) && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          {title && <h2 className="text-base font-semibold">{title}</h2>}
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

const TONES = {
  primary: "bg-accent text-accent-ink hover:opacity-90",
  secondary: "border border-line bg-surface hover:bg-sunken",
  danger: "border border-line bg-surface text-danger hover:bg-danger-soft",
  quiet: "hover:bg-sunken",
};
export function Button({ tone = "secondary", className, type = "button", ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { tone?: keyof typeof TONES }) {
  return (
    <button type={type} {...rest}
      className={cx("inline-flex min-h-9 items-center justify-center gap-2 rounded-md px-3 py-1.5 font-medium transition disabled:cursor-not-allowed disabled:opacity-50", TONES[tone], className)} />
  );
}

const field = "w-full min-h-9 rounded-md border border-line bg-surface px-3 py-1.5 placeholder:text-muted disabled:opacity-60";
type Labelled = { label: string; hint?: string; hideLabel?: boolean };
function Field({ id, label, hint, hideLabel, children }: Labelled & { id: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <label htmlFor={id} className={hideLabel ? "sr-only" : "mb-1 block font-medium"}>{label}</label>
      {children}
      {hint && <p id={`${id}-hint`} className="mt-1 text-xs text-muted">{hint}</p>}
    </div>
  );
}
export function Input({ label, hint, hideLabel, className, ...rest }: Labelled & InputHTMLAttributes<HTMLInputElement>) {
  const id = useId();
  return <Field {...{ id, label, hint, hideLabel }}><input id={id} aria-describedby={hint ? `${id}-hint` : undefined} {...rest} className={cx(field, className)} /></Field>;
}
export function TextArea({ label, hint, hideLabel, className, rows = 3, ...rest }: Labelled & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  const id = useId();
  return <Field {...{ id, label, hint, hideLabel }}><textarea id={id} rows={rows} aria-describedby={hint ? `${id}-hint` : undefined} {...rest} className={cx(field, className)} /></Field>;
}
export function Select({ label, hint, hideLabel, options, className, ...rest }: Labelled & SelectHTMLAttributes<HTMLSelectElement> & { options: [string | number, string][] }) {
  const id = useId();
  return (
    <Field {...{ id, label, hint, hideLabel }}>
      <select id={id} {...rest} className={cx(field, className)}>{options.map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select>
    </Field>
  );
}
export function Check({ label, hint, ...rest }: { label: string; hint?: string } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="flex items-start gap-2">
      <input type="checkbox" {...rest} className="mt-0.5 size-4 accent-[var(--accent)]" />
      <span><span className="font-medium">{label}</span>{hint && <span className="block text-xs text-muted">{hint}</span>}</span>
    </label>
  );
}

const BADGES = { plain: "bg-sunken text-ink", good: "bg-accent-soft text-accent", warn: "bg-warn-soft text-warn", bad: "bg-danger-soft text-danger" };
export function Badge({ tone = "plain", children }: { tone?: keyof typeof BADGES; children: ReactNode }) {
  return <span className={cx("inline-flex items-center whitespace-nowrap rounded px-2 py-0.5 text-xs font-medium", BADGES[tone])}>{children}</span>;
}

export function Notice({ tone = "bad", children }: { tone?: "bad" | "warn" | "good"; children: ReactNode }) {
  if (!children) return null;
  return <div role={tone === "bad" ? "alert" : "status"} className={cx("rounded-md px-3 py-2", BADGES[tone])}>{children}</div>;
}
export const Empty = ({ children }: { children: ReactNode }) => <p className="py-8 text-center text-muted">{children}</p>;

/** Loading, error and empty states in one place. */
export function Loaded<T>({ data, error, children, empty }: { data?: T; error?: string; children: (data: T) => ReactNode; empty?: string }) {
  if (data === undefined) return error ? <Notice>{error}</Notice> : <p className="py-8 text-center text-muted" role="status">Loading…</p>;
  if (empty && Array.isArray(data) && data.length === 0) return <Empty>{empty}</Empty>;
  return <>{error && <div className="mb-3"><Notice tone="warn">Showing older data. {error}</Notice></div>}{children(data)}</>;
}

export function Dialog({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  const heading = useId();
  useEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open) dialog.showModal();
  }, []);
  return (
    <dialog ref={ref} onClose={onClose} aria-labelledby={heading}
      className={cx("m-auto max-h-[90dvh] w-[calc(100%-2rem)] overflow-y-auto rounded-lg border border-line bg-surface p-5 text-ink backdrop:bg-black/40", wide ? "max-w-3xl" : "max-w-lg")}>
      <div className="mb-4 flex items-center justify-between">
        <h2 id={heading} className="text-lg font-semibold">{title}</h2>
        <Button tone="quiet" aria-label="Close" onClick={onClose}><X size={18} /></Button>
      </div>
      {children}
    </dialog>
  );
}

export function Table({ head, children }: { head: string[]; children: ReactNode }) {
  return (
    <div className="relative overflow-x-auto">
      <table className="w-full text-left [&_td]:border-t [&_td]:border-line [&_td]:px-3 [&_td]:py-2.5 [&_td]:align-top [&_td>button]:-my-1.5 [&_th]:px-3 [&_th]:pb-2">
        <thead className="text-xs text-muted"><tr>{head.map((h) => <th key={h} scope="col" className="font-medium">{h}</th>)}</tr></thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

export function Tabs({ tabs, active, onChange }: { tabs: [string, string][]; active: string; onChange: (tab: string) => void }) {
  return (
    <div role="tablist" className="mb-5 flex gap-1 overflow-x-auto border-b border-line">
      {tabs.map(([key, label]) => (
        <button key={key} role="tab" type="button" aria-selected={active === key} onClick={() => onChange(key)}
          className={cx("-mb-px whitespace-nowrap border-b-2 px-3 py-2 font-medium", active === key ? "border-accent text-accent" : "border-transparent text-muted hover:text-ink")}>{label}</button>
      ))}
    </div>
  );
}

export function Stat({ label, value, note }: { label: string; value: ReactNode; note?: string }) {
  return (
    <div className="rounded-lg border border-line bg-surface p-4">
      <div className="text-muted">{label}</div>
      <div className="mt-1 text-2xl font-semibold">{value}</div>
      {note && <div className="mt-1 text-xs text-muted">{note}</div>}
    </div>
  );
}
