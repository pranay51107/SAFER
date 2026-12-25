import type { PropsWithChildren, ReactNode } from "react";

export function PageHeader({ title, subtitle, action }: { title: string; subtitle: string; action?: ReactNode }) {
  return (
    <div className="page-header">
      <div>
        <p className="eyebrow">SAFER / OPERATIONS</p>
        <h1>{title}</h1>
        <p className="muted">{subtitle}</p>
      </div>
      {action}
    </div>
  );
}

export function Panel({ title, children, className = "" }: PropsWithChildren<{ title?: string; className?: string }>) {
  return (
    <section className={`panel ${className}`}>
      {title && <h2 className="panel-title">{title}</h2>}
      {children}
    </section>
  );
}

export function MetricCard({ label, value, note, help }: { label: string; value: string | number; note?: string; help?: string }) {
  return (
    <div className="metric-card" title={help}>
      <span className="metric-label">{label}</span>
      <strong>{value}</strong>
      {note && <span className="metric-note">{note}</span>}
    </div>
  );
}

export function StateMessage({ kind, children }: PropsWithChildren<{ kind: "loading" | "error" | "empty" }>) {
  return <div className={`state-message state-${kind}`} role={kind === "error" ? "alert" : "status"}>{children}</div>;
}

export function DataTable({
  columns,
  rows,
  rowKey,
}: {
  columns: Array<{ key: string; label: string; render?: (row: Record<string, unknown>) => ReactNode }>;
  rows: Array<Record<string, unknown>>;
  rowKey: string;
}) {
  if (rows.length === 0) return <StateMessage kind="empty">No information is available for this account.</StateMessage>;
  return (
    <div className="table-scroll">
      <table>
        <thead><tr>{columns.map((column) => <th key={column.key}>{column.label}</th>)}</tr></thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={`${String(row[rowKey] ?? "row")}-${index}`}>
              {columns.map((column) => (
                <td key={column.key}>{column.render ? column.render(row) : displayValue(row[column.key])}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function displayValue(value: unknown): ReactNode {
  if (value === null || value === undefined || value === "") return <span className="muted">N/A</span>;
  if (typeof value === "number") return Number.isFinite(value) ? value.toLocaleString(undefined, { maximumFractionDigits: 3 }) : "N/A";
  if (typeof value === "string" || typeof value === "boolean") return String(value);
  return <span className="muted">Details</span>;
}

export function StatusPill({ status }: { status?: string }) {
  const safe = status?.toLowerCase() ?? "unavailable";
  return <span className={`status-pill status-${safe.replace(/[^a-z0-9-]/g, "")}`}>{status ?? "N/A"}</span>;
}

export function ErrorState({ error }: { error: Error }) {
  return <StateMessage kind="error">{error.message}</StateMessage>;
}
