import React from "react";
import { clsx } from "clsx";
import { AlertCircle, Inbox, Loader2 } from "lucide-react";

export function Button({
  variant = "primary",
  className,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "danger" | "ghost";
}) {
  return (
    <button
      {...props}
      className={clsx(
        "inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:cursor-not-allowed disabled:opacity-50",
        variant === "primary" && "bg-slate-900 text-white hover:bg-slate-800",
        variant === "secondary" &&
          "border border-slate-300 bg-white text-slate-800 hover:bg-slate-50",
        variant === "danger" && "bg-red-600 text-white hover:bg-red-700",
        variant === "ghost" && "text-slate-700 hover:bg-slate-100",
        className
      )}
    />
  );
}

export function Input({
  className,
  ...props
}: React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      {...props}
      className={clsx(
        "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none focus:ring-1 focus:ring-blue-600",
        className
      )}
    />
  );
}

export function Card({
  title,
  description,
  actions,
  children,
  className,
}: {
  title?: string;
  description?: string;
  actions?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <section
      className={clsx(
        "rounded-xl border border-slate-200 bg-white shadow-sm",
        className
      )}
    >
      {(title || actions) && (
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-5 py-4">
          <div>
            {title && <h2 className="text-base font-semibold text-slate-900">{title}</h2>}
            {description && <p className="text-xs text-slate-500">{description}</p>}
          </div>
          {actions}
        </header>
      )}
      <div className="p-5">{children}</div>
    </section>
  );
}

export function StatusBadge({
  status,
}: {
  status: string;
}) {
  const tone =
    status === "active" || status === "success"
      ? "bg-emerald-50 text-emerald-700 ring-emerald-600/20"
      : status === "denied" || status === "failure" || status === "suspended"
        ? "bg-red-50 text-red-700 ring-red-600/20"
        : "bg-slate-100 text-slate-700 ring-slate-500/20";

  return (
    <span
      className={clsx(
        "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset",
        tone
      )}
    >
      {status}
    </span>
  );
}

export function AsyncState({
  loading,
  error,
  empty,
  emptyLabel = "No hay registros disponibles.",
  children,
}: {
  loading: boolean;
  error: Error | null;
  empty: boolean;
  emptyLabel?: string;
  children: React.ReactNode;
}) {
  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 py-12 text-sm text-slate-500">
        <Loader2 className="h-4 w-4 animate-spin" />
        <span>Cargando datos...</span>
      </div>
    );
  }
  if (error) {
    return (
      <div
        role="alert"
        className="flex items-center gap-3 rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-800"
      >
        <AlertCircle className="h-5 w-5 shrink-0" />
        <span>{error.message}</span>
      </div>
    );
  }
  if (empty) {
    return (
      <div className="flex flex-col items-center justify-center gap-2 py-12 text-sm text-slate-500">
        <Inbox className="h-6 w-6 text-slate-400" />
        <span>{emptyLabel}</span>
      </div>
    );
  }
  return <>{children}</>;
}

export const selectClass =
  "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-600 focus:outline-none focus:ring-1 focus:ring-blue-600";

export function FormError({ error }: { error: unknown }) {
  const text = error instanceof Error ? error.message : null;
  return text ? (
    <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-2 text-sm text-red-700">
      {text}
    </p>
  ) : null;
}

/** Label tied to its control by id, so the accessible name is the label only
 * (a wrapping label would also include a select's option texts). */
export function Field({ label, children }: { label: string; children: React.ReactElement<{ id?: string }> }) {
  const id = React.useId();
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block text-xs font-medium text-slate-600">
        {label}
      </label>
      {React.cloneElement(children, { id })}
    </div>
  );
}
