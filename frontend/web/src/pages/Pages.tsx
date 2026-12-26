import { useState, type FormEvent } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ErrorState, DataTable, MetricCard, PageHeader, Panel, StateMessage, StatusPill } from "../components/ui";
import { useApiQuery } from "../hooks/useApi";
import { ApiError, apiDownload, apiRequest, newIdempotencyKey } from "../services/api";
import { useNativeAuth } from "../components/AuthProvider";
import type {
  PageResponse,
  Principal,
  RunCreateRequest,
  RunSummary,
  SimulationResult,
  UserRole,
} from "../types/api";

type Row = Record<string, unknown>;

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000").replace(/\/$/, "");

const roleLabel = (role: UserRole) => role.replaceAll("_", " ");
const numberText = (value: unknown) =>
  typeof value === "number" && Number.isFinite(value)
    ? value.toLocaleString(undefined, { maximumFractionDigits: 3 })
    : "N/A";
const percentText = (value: unknown) =>
  typeof value === "number" && Number.isFinite(value)
    ? `${numberText(value * 100)}%`
    : "N/A";
const text = (value: unknown) => (typeof value === "string" || typeof value === "number" ? String(value) : "N/A");
const reportFieldLabels: Record<string, string> = {
  action: "Action",
  actor_id: "Actor",
  target_id: "Target",
  outcome: "Outcome",
  mesh_metrics: "Network metrics",
  trust_states: "Trust assessments",
  assessments: "Evidence assessments",
  validations: "Evidence validations",
  network_events: "Network activity",
  safer_mae: "SAFER MAE",
  safer_rmse: "SAFER RMSE",
  safer_valid_estimate_count: "SAFER valid estimates",
  arithmetic_mean_mae: "Arithmetic mean MAE",
  arithmetic_mean_rmse: "Arithmetic mean RMSE",
  baseline_valid_estimate_count: "Baseline valid estimates",
};

function reportFieldLabel(key: string): string {
  return reportFieldLabels[key] ?? key.replaceAll("_", " ").replace(/\b[a-z]/g, (letter) => letter.toUpperCase());
}

function ReportData({ value, collapsible = false }: { value: unknown; collapsible?: boolean }) {
  if (value === null || value === undefined) return <span className="muted">No result data is available.</span>;
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="muted">No entries recorded.</span>;
    const entries = (
      <ul className="report-list">
        {value.map((item, index) => <li key={index}><ReportData value={item} collapsible={typeof item === "object" && item !== null} /></li>)}
      </ul>
    );
    return collapsible
      ? <details className="report-collapsible"><summary>{value.length} entries</summary>{entries}</details>
      : entries;
  }
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>);
    if (entries.length === 0) return <span className="muted">No details recorded.</span>;
    const content = (
      <dl className="report-data">
        {entries.map(([key, item]) => (
          <div key={key} className="report-data-item">
            <dt>{reportFieldLabel(key)}</dt>
            <dd><ReportData value={item} collapsible={typeof item === "object" && item !== null} /></dd>
          </div>
        ))}
      </dl>
    );
    return collapsible
      ? <details className="report-collapsible"><summary>{entries.length} fields</summary>{content}</details>
      : content;
  }
  if (typeof value === "boolean") return <span>{value ? "Yes" : "No"}</span>;
  if (typeof value === "number") return <span>{numberText(value)}</span>;
  return <span>{typeof value === "string" ? value : String(value)}</span>;
}

function usePage<T extends Row>(key: string, path: string, enabled = true) {
  return useApiQuery<PageResponse<T>>([key], path, { enabled });
}

export function LandingPage() {
  const navigate = useNavigate();
  const { isAuthenticated } = useNativeAuth();
  return (
    <main className="landing">
      <div className="landing-mark">SAFER <span>PS-07</span></div>
      <div className="landing-content">
        <p className="eyebrow">RESILIENT MULTI-AGENT INTELLIGENCE</p>
        <h1>Operational clarity<br /><span>under uncertainty.</span></h1>
        <p className="landing-copy">A controlled research and decision-support platform for heterogeneous sensing, independent evidence, trust-aware reconciliation, and constrained communication.</p>
        <button className="button button-primary" onClick={() => navigate(isAuthenticated ? "/overview" : "/login")}>
          {isAuthenticated ? "Open operations console" : "Secure sign in"} <span aria-hidden="true">→</span>
        </button>
        <p className="landing-note">Access is provisioned by an administrator. The platform does not offer public self-registration.</p>
      </div>
      <div className="landing-footer"><span>SIMULATION / RESEARCH</span><span>AUTHENTICATED ACCESS ONLY</span></div>
    </main>
  );
}

export function LoginPage() {
  const navigate = useNavigate();
  const { isAuthenticated, isLoading, login } = useNativeAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [emailError, setEmailError] = useState<string | null>(null);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  if (isLoading) return <StateMessage kind="loading">Checking identity session…</StateMessage>;
  if (isAuthenticated) return <Navigate to="/overview" replace />;
  return (
    <main className="login-screen">
      <Panel className="login-panel">
        <p className="eyebrow">SAFER ACCESS</p>
        <h1>Sign in securely</h1>
        <p className="muted">Sign in with your SAFER account.</p>
        <form
          className="form-grid"
          onSubmit={async (event) => {
            event.preventDefault();
            setEmailError(null);
            setPasswordError(null);
            if (!email.trim()) {
              setEmailError("Please enter your email address.");
              return;
            }
            if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
              setEmailError("Please enter a valid email address.");
              return;
            }
            if (!password) {
              setPasswordError("Please enter your password.");
              return;
            }
            setSubmitting(true);
            setError(null);
            try {
              await login(email, password);
              navigate("/overview");
            } catch (loginError) {
              setError(loginError instanceof Error ? loginError.message : "Login failed");
            } finally {
              setSubmitting(false);
            }
          }}
        >
          <label>Email<input id="login-email" type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
          {emailError && <p className="field-error" role="alert">{emailError}</p>}
          <label>Password
            <span className="password-control">
              <input id="login-password" type={showPassword ? "text" : "password"} autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} />
              <button type="button" className="password-toggle" aria-label={showPassword ? "Hide password" : "Show password"} onClick={() => setShowPassword((visible) => !visible)}>
                {showPassword ? "Hide" : "Show"}
              </button>
            </span>
          </label>
          {passwordError && <p className="field-error" role="alert">{passwordError}</p>}
          {error && <ErrorState error={new Error(error)} />}
          <button className="button button-primary full-width" disabled={submitting}>
            {submitting ? "Signing in…" : "Continue"}
          </button>
          <button type="button" className="text-link" onClick={() => navigate("/forgot-password")}>Forgot password?</button>
        </form>
      </Panel>
    </main>
  );
}

export function RegisterPage() {
  const navigate = useNavigate();
  const [invitationToken, setInvitationToken] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  return (
    <main className="login-screen">
      <Panel className="login-panel">
        <p className="eyebrow">SAFER ACCOUNT SETUP</p>
        <h1>Activate your account</h1>
        <p className="muted">Use the one-time invitation token issued by a SAFER administrator.</p>
        <form
          className="form-grid"
          onSubmit={async (event) => {
            event.preventDefault();
            setSubmitting(true);
            setError(null);
            try {
              const response = await fetch(`${API_BASE}/api/v1/auth/register`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                  invitation_token: invitationToken,
                  email,
                  password,
                }),
              });
              const body = await response.json().catch(() => null);
              if (!response.ok) {
                throw new Error(body?.message ?? "Account activation failed");
              }
              navigate("/login");
            } catch (registrationError) {
              setError(registrationError instanceof Error ? registrationError.message : "Account activation failed");
            } finally {
              setSubmitting(false);
            }
          }}
        >
          <label>Account activation code<input type="text" required minLength={32} value={invitationToken} onChange={(event) => setInvitationToken(event.target.value)} /></label>
          <label>Email<input type="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
          <label>Password<input type="password" required minLength={12} value={password} onChange={(event) => setPassword(event.target.value)} /></label>
          {error && <ErrorState error={new Error(error)} />}
          <button className="button button-primary full-width" disabled={submitting}>
            {submitting ? "Activating…" : "Activate account"}
          </button>
        </form>
      </Panel>
    </main>
  );
}

export function ForgotPasswordPage() {
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [emailError, setEmailError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  return (
    <main className="login-screen">
      <Panel className="login-panel">
        <p className="eyebrow">SAFER ACCOUNT RECOVERY</p>
        <h1>Forgot password?</h1>
        <p className="muted">Enter your account email. We will prepare a recovery link when an active account is found.</p>
        <form
          className="form-grid"
          onSubmit={async (event) => {
            event.preventDefault();
            setEmailError(null);
            setMessage(null);
            if (!email.trim()) {
              setEmailError("Please enter your email address.");
              return;
            }
            if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
              setEmailError("Please enter a valid email address.");
              return;
            }
            setSubmitting(true);
            try {
              const response = await fetch(`${API_BASE}/api/v1/auth/forgot-password`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ email }),
              });
              if (!response.ok && response.status !== 429) {
                throw new Error("We couldn't connect to SAFER. Please try again shortly.");
              }
              setMessage(
                response.status === 429
                  ? "Too many attempts. Please wait before trying again."
                  : "If an active account exists for this email, recovery instructions have been prepared.",
              );
            } catch {
              setMessage("We couldn't connect to SAFER. Please try again shortly.");
            } finally {
              setSubmitting(false);
            }
          }}
        >
          <label>Email<input type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
          {emailError && <p className="field-error" role="alert">{emailError}</p>}
          {message && <StateMessage kind={message.startsWith("Too many") || message.startsWith("We couldn't") ? "error" : "empty"}>{message}</StateMessage>}
          <button className="button button-primary full-width" disabled={submitting}>
            {submitting ? "Preparing recovery…" : "Continue"}
          </button>
          <button type="button" className="text-link" onClick={() => navigate("/login")}>Return to sign in</button>
        </form>
      </Panel>
    </main>
  );
}

export function ResetPasswordPage() {
  const navigate = useNavigate();
  const [token, setToken] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  return (
    <main className="login-screen">
      <Panel className="login-panel">
        <p className="eyebrow">SAFER ACCOUNT RECOVERY</p>
        <h1>Set a new password</h1>
        {success ? (
          <>
            <StateMessage kind="empty">Your password was updated. Sign in with your new password.</StateMessage>
            <button className="button button-primary full-width" onClick={() => navigate("/login")}>Return to sign in</button>
          </>
        ) : (
          <form
            className="form-grid"
            onSubmit={async (event) => {
              event.preventDefault();
              setError(null);
              if (password.length < 12) {
                setError("Your password must contain at least 12 characters.");
                return;
              }
              if (password !== confirmPassword) {
                setError("The passwords do not match.");
                return;
              }
              setSubmitting(true);
              try {
                const response = await fetch(`${API_BASE}/api/v1/auth/reset-password`, {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({ token, password }),
                });
                const body = await response.json().catch(() => null);
                if (!response.ok) {
                  throw new Error(body?.message ?? "This recovery link is invalid or has expired.");
                }
                setSuccess(true);
              } catch (resetError) {
                setError(resetError instanceof Error ? resetError.message : "This recovery link is invalid or has expired.");
              } finally {
                setSubmitting(false);
              }
            }}
          >
            <label>Recovery code<input type="text" autoComplete="off" required minLength={32} value={token} onChange={(event) => setToken(event.target.value)} /></label>
            <label>New password
              <span className="password-control">
                <input type={showPassword ? "text" : "password"} autoComplete="new-password" required minLength={12} value={password} onChange={(event) => setPassword(event.target.value)} />
                <button type="button" className="password-toggle" aria-label={showPassword ? "Hide passwords" : "Show passwords"} onClick={() => setShowPassword((visible) => !visible)}>
                  {showPassword ? "Hide" : "Show"}
                </button>
              </span>
            </label>
            <label>Confirm new password<input type={showPassword ? "text" : "password"} autoComplete="new-password" required minLength={12} value={confirmPassword} onChange={(event) => setConfirmPassword(event.target.value)} /></label>
            {error && <ErrorState error={new Error(error)} />}
            <button className="button button-primary full-width" disabled={submitting}>
              {submitting ? "Updating password…" : "Update password"}
            </button>
            <button type="button" className="text-link" onClick={() => navigate("/login")}>Return to sign in</button>
          </form>
        )}
      </Panel>
    </main>
  );
}

export function OverviewPage() {
  const query = useApiQuery<Record<string, unknown>>(["overview"], "/dashboard/overview");
  const profile = useApiQuery<Principal>(["principal"], "/auth/me");
  const metrics = query.data?.metrics as Record<string, unknown> | null | undefined;
  const mesh = metrics?.mesh_metrics as Record<string, unknown> | undefined;
  const trustAverage = typeof query.data?.mean_trust === "number" ? query.data.mean_trust : null;
  const role = profile.data?.role;
  const title = role === "SECURITY_ANALYST"
    ? "Security Overview"
    : role === "RESEARCHER"
      ? "Research Overview"
      : role === "OPERATIONS_CONTROLLER"
        ? "Operations Overview"
        : "Overview";
  return (
    <>
      <PageHeader title={title} subtitle="A summary of completed work and the latest saved results available to your account." />
      {query.isLoading ? <StateMessage kind="loading">Loading your latest results…</StateMessage> :
        query.isError ? <ErrorState error={query.error} /> : (
          <>
            <div className="metric-grid">
              <MetricCard
                label={role === "RESEARCHER" ? "Completed experiments" : role === "OPERATIONS_CONTROLLER" ? "Completed simulations" : "Completed runs"}
                value={text(query.data?.completed_run_count)}
                note="Available to your account"
              />
              {role !== "RESEARCHER" && <MetricCard label="Mean expected trust" value={trustAverage === null ? "N/A" : trustAverage.toFixed(3)} note="Latest completed run" />}
              <MetricCard label="Packet delivery" value={percentText(mesh?.packet_delivery_ratio)} note="Simulated mesh" help="Percentage of messages successfully delivered across the simulated mesh." />
              <MetricCard label="Partitions" value={text(mesh?.partitions)} note="Latest completed run" help="Number of network partition events observed during the simulation." />
            </div>
            <div className="content-grid">
              <Panel title="SAFER performance">
                <div className="comparison-grid">
                  <MetricCard label="SAFER MAE" value={numberText(metrics?.safer_mae)} help="Mean absolute error: the average distance between SAFER estimates and reference positions." />
                  <MetricCard label="Arithmetic baseline MAE" value={numberText(metrics?.arithmetic_mean_mae)} help="Mean absolute error for the simple arithmetic comparison estimate." />
                  <MetricCard label="SAFER RMSE" value={numberText(metrics?.safer_rmse)} help="Root mean square error: emphasizes larger estimation deviations." />
                  <MetricCard label="Arithmetic baseline RMSE" value={numberText(metrics?.arithmetic_mean_rmse)} help="Root mean square error for the simple arithmetic comparison estimate." />
                </div>
                <div className="comparison-grid">
                  <MetricCard label="SAFER valid estimates" value={text(metrics?.safer_valid_estimate_count)} help="Finite SAFER estimates compared with available reference positions." />
                  <MetricCard label="Baseline valid estimates" value={text(metrics?.baseline_valid_estimate_count)} help="Finite arithmetic-baseline estimates compared with available reference positions." />
                </div>
                <p className="table-footnote">Each MAE and RMSE uses the same per-tick reference sequence and only finite estimate/reference pairs. N/A means no valid estimate pairs were available.</p>
              </Panel>
              <Panel title={role === "RESEARCHER" ? "Latest experiment" : "Latest simulation"}>
                <p className="large-value">{text((query.data?.latest_run as Row | null)?.run_id)}</p>
                <p className="muted">Result source: {query.data?.metrics_available ? "completed and saved simulation" : "no completed simulation available"}</p>
                <StatusPill status={text((query.data?.latest_run as Row | null)?.status)} />
              </Panel>
            </div>
          </>
        )}
    </>
  );
}

export function AgentNetworkPage() {
  const [agentFilter, setAgentFilter] = useState("");
  const filter = agentFilter.trim();
  const query = useApiQuery<PageResponse<Row>>(
    ["agents", filter],
    `/agents?page=1&page_size=100${filter ? `&agent_id=${encodeURIComponent(filter)}` : ""}`,
  );
  const snapshots: Row[] = (query.data?.items ?? []).map((snapshot) => ({
    ...snapshot,
    snapshot_id: `${text(snapshot.run_id)}:${text(snapshot.agent_id)}`,
  }));
  const latestByAgent = new Map<string, Row>();
  for (const snapshot of snapshots) {
    const id = text(snapshot.agent_id);
    if (!latestByAgent.has(id)) latestByAgent.set(id, snapshot);
  }
  const position = (row: Row) =>
    Array.isArray(row.position) ? row.position.map(numberText).join(", ") : "N/A";
  return (
    <>
      <PageHeader title="Agent Network" subtitle="Current agent identities and historical snapshots from your completed runs." />
      <Panel title="Current agents">
        <label className="search-field">Filter by agent ID<input value={agentFilter} onChange={(event) => setAgentFilter(event.target.value)} /></label>
        {query.isLoading ? <StateMessage kind="loading">Loading agent records…</StateMessage> :
          query.isError ? <ErrorState error={query.error} /> :
            <DataTable rowKey="agent_id" rows={[...latestByAgent.values()]} columns={[
              { key: "agent_id", label: "Agent ID" },
              { key: "sensor_type", label: "Sensor" },
              { key: "position", label: "Position", render: position },
              { key: "communication_range", label: "Comm. range", render: (row) => numberText(row.communication_range) },
              { key: "attack_type", label: "Simulation behavior" },
              { key: "run_id", label: "Latest run" },
              { key: "run_completed_at", label: "Snapshot time" },
            ]} />}
        <p className="table-footnote">{latestByAgent.size} unique agents represented by the latest available snapshot for each ID.</p>
      </Panel>
      <Panel title="Historical agent snapshots">
        {query.isLoading ? <StateMessage kind="loading">Loading agent history…</StateMessage> :
          query.isError ? <ErrorState error={query.error} /> :
            <DataTable rowKey="snapshot_id" rows={snapshots} columns={[
              { key: "agent_id", label: "Agent ID" },
              { key: "sensor_type", label: "Sensor" },
              { key: "position", label: "Position", render: position },
              { key: "communication_range", label: "Comm. range", render: (row) => numberText(row.communication_range) },
              { key: "attack_type", label: "Simulation behavior" },
              { key: "run_id", label: "Run" },
              { key: "run_completed_at", label: "Run completed" },
            ]} />}
        <p className="table-footnote">Repeated IDs here are separate saved snapshots, not additional agents.</p>
      </Panel>
    </>
  );
}

export function TrustPage() {
  const [agentFilter, setAgentFilter] = useState("");
  const filter = agentFilter.trim();
  const query = useApiQuery<PageResponse<Row>>(
    ["trust-history", filter],
    `/trust/history?page=1&page_size=100${filter ? `&agent_id=${encodeURIComponent(filter)}` : ""}`,
  );
  const history: Row[] = (query.data?.items ?? []).map((snapshot) => ({
    ...snapshot,
    snapshot_id: `${text(snapshot.run_id)}:${text(snapshot.agent_id)}`,
  }));
  const latestByAgent = new Map<string, Row>();
  for (const snapshot of history) {
    const id = text(snapshot.agent_id);
    if (!latestByAgent.has(id)) latestByAgent.set(id, snapshot);
  }
  const current = [...latestByAgent.values()];
  const chartData = current.map((row) => ({
    agent_id: text(row.agent_id),
    trust: typeof row.trust === "number" ? row.trust : null,
  })).filter((row) => row.trust !== null);
  return (
    <>
      <PageHeader title="Trust Assessment" subtitle="Expected trust estimates, eligibility and final snapshots from completed runs." />
      <div className="content-grid">
        <Panel title="Latest expected trust">
          <label className="search-field">Filter by agent ID<input value={agentFilter} onChange={(event) => setAgentFilter(event.target.value)} /></label>
          {query.isLoading ? <StateMessage kind="loading">Loading trust history…</StateMessage> :
            query.isError ? <ErrorState error={query.error} /> :
              chartData.length ? (
                <div className="chart-wrap"><ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chartData} margin={{ top: 8, right: 12, bottom: 8, left: -18 }}>
                    <CartesianGrid stroke="#24324a" vertical={false} />
                    <XAxis dataKey="agent_id" stroke="#8292a9" />
                    <YAxis domain={[0, 1]} stroke="#8292a9" />
                    <Tooltip contentStyle={{ background: "#111b2d", border: "1px solid #24324a" }} />
                    <Bar dataKey="trust" fill="#4bc5d8" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer></div>
              ) : <StateMessage kind="empty">No expected trust snapshots are available.</StateMessage>}
          <p className="table-footnote">The chart uses only the newest available snapshot for each agent ID. Values marked INSUFFICIENT_HISTORY are estimates, not decision-eligible trust.</p>
        </Panel>
        <Panel title="Latest available agent trust">
          {query.isLoading ? <StateMessage kind="loading">Loading…</StateMessage> :
            query.isError ? <ErrorState error={query.error} /> :
              <DataTable rowKey="agent_id" rows={current} columns={[
                { key: "agent_id", label: "Agent" },
                { key: "trust", label: "Expected trust", render: (row) => numberText(row.trust) },
                { key: "eligibility", label: "Eligibility" },
                { key: "run_id", label: "Latest run" },
                { key: "timestamp", label: "Snapshot time" },
              ]} />}
        </Panel>
        <Panel title="Historical trust snapshots">
          {query.isLoading ? <StateMessage kind="loading">Loading trust history…</StateMessage> :
            query.isError ? <ErrorState error={query.error} /> :
              <DataTable rowKey="snapshot_id" rows={history} columns={[
                { key: "agent_id", label: "Agent" },
                { key: "trust", label: "Expected trust", render: (row) => numberText(row.trust) },
                { key: "eligibility", label: "Eligibility" },
                { key: "run_id", label: "Run" },
                { key: "timestamp", label: "Run completed" },
              ]} />}
          <p className="table-footnote">Historical rows are one final trust snapshot per agent per completed run, not per-event history. INSUFFICIENT_HISTORY indicates the estimate is not yet eligible for trust-based decisions.</p>
        </Panel>
      </div>
    </>
  );
}

export function EvidencePage() {
  const [search, setSearch] = useState("");
  const query = useApiQuery<PageResponse<Row>>(
    ["evidence", search.trim()],
    `/evidence?page=1&page_size=100${search.trim() ? `&q=${encodeURIComponent(search.trim())}` : ""}`,
  );
  return (
    <>
      <PageHeader title="Evidence Analysis" subtitle="Inspect accepted evidence, its source, and recorded lineage." />
      <Panel title="Evidence records">
        <label className="search-field">Search evidence ID, source agent, sensor, target or provenance
          <input maxLength={80} value={search} onChange={(event) => setSearch(event.target.value)} />
        </label>
        {query.isLoading ? <StateMessage kind="loading">Loading evidence…</StateMessage> :
          query.isError ? <ErrorState error={query.error} /> :
            <DataTable rowKey="id" rows={query.data?.items ?? []} columns={[
              { key: "id", label: "Evidence ID" },
              { key: "reporting_agent_id", label: "Source agent" },
              { key: "evidence_type", label: "Type" },
              { key: "metadata", label: "Sensor / target", render: (row) => {
                const metadata = row.metadata as Row | undefined;
                return `${text(metadata?.sensor_type)} / ${text(metadata?.target_id)}`;
              } },
              { key: "timestamp", label: "Timestamp" },
              { key: "value", label: "Measurement", render: (row) => numberText(row.value) },
              { key: "lineage_ids", label: "Lineage", render: (row) =>
                Array.isArray(row.lineage_ids) ? row.lineage_ids.join(", ") || "None recorded" : "N/A" },
              { key: "run_id", label: "Run" },
              { key: "metadata", label: "Details", render: (row) => (
                <details><summary>Evidence context</summary><ReportData value={row.metadata} /></details>
              ) },
            ]} />}
        <p className="table-footnote">Search is applied to records scoped to your owned runs and organization.</p>
      </Panel>
    </>
  );
}

export function ConsensusPage() {
  const query = useApiQuery<Record<string, unknown>>(["overview"], "/dashboard/overview");
  const result = query.data?.metrics as Record<string, unknown> | null | undefined;
  const chartData = result ? [
    { name: "SAFER", MAE: typeof result.safer_mae === "number" ? result.safer_mae : null, RMSE: typeof result.safer_rmse === "number" ? result.safer_rmse : null },
    { name: "Arithmetic", MAE: typeof result.arithmetic_mean_mae === "number" ? result.arithmetic_mean_mae : null, RMSE: typeof result.arithmetic_mean_rmse === "number" ? result.arithmetic_mean_rmse : null },
  ] : [];
  return (
    <>
      <PageHeader title="Consensus & Fusion" subtitle="SAFER and the arithmetic baseline are compared against the same reference positions." />
      {query.isLoading ? <StateMessage kind="loading">Loading comparison…</StateMessage> :
        query.isError ? <ErrorState error={query.error} /> :
          <Panel title="SAFER versus arithmetic baseline">
            {chartData.some((row) => row.MAE !== null || row.RMSE !== null) ? <div className="chart-wrap"><ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData} margin={{ top: 10, right: 16, bottom: 8, left: 0 }}>
                <CartesianGrid stroke="#24324a" vertical={false} />
                <XAxis dataKey="name" stroke="#8292a9" />
                <YAxis stroke="#8292a9" />
                <Tooltip contentStyle={{ background: "#111b2d", border: "1px solid #24324a" }} />
                <Bar dataKey="MAE" fill="#4bc5d8" radius={[4, 4, 0, 0]} />
                <Bar dataKey="RMSE" fill="#7d8df5" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer></div> : <StateMessage kind="empty">No completed simulation is available for comparison.</StateMessage>}
            <div className="comparison-grid">
              <MetricCard label="SAFER valid estimates" value={text(result?.safer_valid_estimate_count)} help="Finite SAFER estimates compared with available reference positions." />
              <MetricCard label="Baseline valid estimates" value={text(result?.baseline_valid_estimate_count)} help="Finite arithmetic-baseline estimates compared with available reference positions." />
            </div>
            <p className="table-footnote">Each MAE and RMSE uses the same per-tick reference sequence and only finite estimate/reference pairs. N/A means no valid estimate pairs were available.</p>
          </Panel>}
    </>
  );
}

export function NetworkPage() {
  const metrics = useApiQuery<Record<string, unknown>>(["network-overview"], "/network/overview");
  const events = usePage<Row>("network-events", "/network/events?page=1&page_size=50");
  const values = metrics.data?.metrics as Row | undefined;
  return (
    <>
      <PageHeader title="Network Performance" subtitle="Message delivery, delay, loss and communication resilience." />
      {metrics.isLoading ? <StateMessage kind="loading">Loading network metrics…</StateMessage> :
        metrics.isError ? <ErrorState error={metrics.error} /> : (
          <div className="metric-grid">
            <MetricCard label="Delivery rate" value={percentText(values?.packet_delivery_ratio)} />
            <MetricCard label="Packet loss" value={percentText(values?.packet_loss_ratio)} help="Dropped packets divided by sent packets; in-flight messages are not counted as dropped. N/A means no packets were sent." />
            <MetricCard label="Partitions" value={text(values?.partitions)} />
            <MetricCard label="Bytes sent" value={text(values?.total_bytes)} />
            <MetricCard label="Throttled messages" value={text(values?.total_throttled)} />
          </div>
        )}
      <Panel title="Network Activity">
        {events.isLoading ? <StateMessage kind="loading">Loading events…</StateMessage> :
          events.isError ? <ErrorState error={events.error} /> :
            <DataTable rowKey="timestamp" rows={events.data?.items ?? []} columns={[
              { key: "sender", label: "Sender" },
              { key: "receiver", label: "Receiver" },
              { key: "delivery_status", label: "Delivery" },
              { key: "delay", label: "Delay" },
              { key: "packet_loss", label: "Packet loss" },
              { key: "partition_count", label: "Partitions" },
              { key: "timestamp", label: "Timestamp" },
            ]} />}
        <p className="table-footnote">A summary of network conditions from completed simulations.</p>
      </Panel>
    </>
  );
}

export function DecisionPage() {
  const decisions = usePage<Row>("decisions", "/decisions?page=1&page_size=100");
  const [selectedRun, setSelectedRun] = useState("");
  const [selectedStatus, setSelectedStatus] = useState("");
  const rows = decisions.data?.items ?? [];
  const runIds = [...new Set(rows.map((row) => text(row.run_id)))];
  const statuses = [...new Set(rows.map((row) => text(row.status)))];
  const filtered = rows.filter((row) =>
    (!selectedRun || row.run_id === selectedRun)
    && (!selectedStatus || row.status === selectedStatus),
  );
  const evidenceList = (value: unknown) => Array.isArray(value)
    ? <details><summary>{value.length} evidence records</summary><ReportData value={value} /></details>
    : "N/A";
  return (
    <>
      <PageHeader title="Decision Intelligence" subtitle="Review saved reconciliation results by run and decision status." />
      <Panel title="Decision history">
        <div className="filter-row">
          <label>Run<select value={selectedRun} onChange={(event) => setSelectedRun(event.target.value)}>
            <option value="">All runs</option>
            {runIds.map((runId) => <option key={runId} value={runId}>{runId}</option>)}
          </select></label>
          <label>Status<select value={selectedStatus} onChange={(event) => setSelectedStatus(event.target.value)}>
            <option value="">All statuses</option>
            {statuses.map((status) => <option key={status} value={status}>{status}</option>)}
          </select></label>
        </div>
        {decisions.isLoading ? <StateMessage kind="loading">Loading decisions…</StateMessage> :
          decisions.isError ? <ErrorState error={decisions.error} /> :
            <DataTable rowKey="decision_id" rows={filtered} columns={[
              { key: "decision_id", label: "Decision ID" },
              { key: "run_id", label: "Run" },
              { key: "logical_timestamp", label: "Timestamp" },
              { key: "status", label: "Decision status" },
              { key: "estimate", label: "Estimate", render: (row) => numberText(row.estimate) },
              { key: "uncertainty", label: "Uncertainty", render: (row) => numberText(row.uncertainty) },
              { key: "contributing_evidence_ids", label: "Accepted evidence", render: (row) => evidenceList(row.contributing_evidence_ids) },
              { key: "excluded", label: "Excluded evidence", render: (row) => evidenceList(row.excluded) },
            ]} />}
        <p className="table-footnote">Only saved decisions from runs available to your account are shown.</p>
      </Panel>
    </>
  );
}

function RunConsole({ runType }: { runType: "simulation" | "experiment" }) {
  const { getAccessTokenSilently } = useNativeAuth();
  const [ticks, setTicks] = useState(10);
  const [seed, setSeed] = useState(42);
  const [jamming, setJamming] = useState(true);
  const [runCount, setRunCount] = useState(1);
  const [totalAgents, setTotalAgents] = useState(10);
  const [byzantineAgents, setByzantineAgents] = useState(1);
  const [batchRuns, setBatchRuns] = useState<Array<{
    index: number;
    seed: number;
    runId?: string;
    status: "pending" | "queued" | "running" | "completed" | "failed";
    progress?: RunSummary["progress"];
    failureCode?: string | null;
    error?: string;
    result?: SimulationResult["result"];
  }>>([]);
  const path = runType === "simulation" ? "/simulations" : "/experiments";
  const queryClient = useQueryClient();
  const createRuns = useMutation({
    mutationFn: async (plan: {
      batchId: string;
      ticks: number;
      seed: number;
      jamming: boolean;
      runCount: number;
      totalAgents: number;
      byzantineAgents: number;
    }) => {
      const token = await getAccessTokenSilently();
      for (let index = 1; index <= plan.runCount; index += 1) {
        const effectiveSeed = plan.seed + (index - 1) * 1000;
        try {
          const configuration: RunCreateRequest = {
            ticks_per_simulation: plan.ticks,
            seed: effectiveSeed,
            original_seed: plan.seed,
            simulated_jamming: plan.jamming,
            batch_id: plan.batchId,
            run_index: index,
            number_of_simulations: plan.runCount,
          };
          if (runType === "simulation") {
            configuration.total_agents = plan.totalAgents;
            configuration.byzantine_agents = plan.byzantineAgents;
          }
          const created = await apiRequest<RunSummary>(path, token, {
            method: "POST",
            headers: { "Idempotency-Key": `${plan.batchId}-${index}` },
            body: JSON.stringify(configuration),
          });
          setBatchRuns((current) => current.map((item) => item.index === index
            ? { ...item, runId: created.run_id, status: created.status, progress: created.progress }
            : item));
          let latest = created;
          while (latest.status !== "completed" && latest.status !== "failed") {
            await new Promise((resolve) => window.setTimeout(resolve, 1000));
            latest = await apiRequest<RunSummary>(
              `${path}/${created.run_id}/status`,
              token,
            );
            setBatchRuns((current) => current.map((item) => item.index === index
              ? {
                  ...item,
                  status: latest.status,
                  progress: latest.progress,
                  failureCode: latest.failure_code,
                }
              : item));
          }
          if (latest.status === "completed") {
            const results = await apiRequest<SimulationResult>(
              `${path}/${created.run_id}/results`,
              token,
            );
            setBatchRuns((current) => current.map((item) => item.index === index
              ? { ...item, result: results.result }
              : item));
          }
        } catch (error) {
          setBatchRuns((current) => current.map((item) => item.index === index && !item.runId
            ? { ...item, error: error instanceof Error ? error.message : "Run submission could not be confirmed." }
            : item));
          throw error;
        }
      }
    },
    onSettled: async () => {
      await queryClient.invalidateQueries({ queryKey: [runType === "simulation" ? "simulations" : "experiments"] });
    },
  });
  const validConfiguration = Number.isSafeInteger(ticks) && ticks >= 1 && ticks <= 100
    && Number.isSafeInteger(seed) && seed >= 0 && seed <= 2 ** 32 - 1
    && Number.isSafeInteger(runCount) && runCount >= 1 && runCount <= 100
    && seed + (runCount - 1) * 1000 <= 2 ** 32 - 1
    && (runType !== "simulation"
      || (Number.isSafeInteger(totalAgents) && totalAgents >= 5 && totalAgents <= 25
        && Number.isSafeInteger(byzantineAgents) && byzantineAgents >= 0
        && byzantineAgents <= totalAgents));
  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!validConfiguration || createRuns.isPending) return;
    const plan = {
      batchId: newIdempotencyKey(),
      ticks,
      seed,
      jamming,
      runCount,
      totalAgents,
      byzantineAgents,
    };
    setBatchRuns(Array.from({ length: runCount }, (_, index) => ({
      index: index + 1,
      seed: seed + index * 1000,
      status: "pending" as const,
    })));
    createRuns.mutate(plan);
  };
  const currentTicks = batchRuns.reduce(
    (total, item) => total + Math.min(completedTickCount(item.progress), ticks),
    0,
  );
  const overallProgress = batchRuns.length > 0 && ticks > 0
    ? currentTicks / (batchRuns.length * ticks)
    : null;
  const metricMean = (key: "safer_mae" | "arithmetic_mean_mae") => {
    const values = batchRuns
      .map((item) => item.result?.[key])
      .filter((value): value is number => typeof value === "number" && Number.isFinite(value));
    return values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null;
  };
  const statusCounts = {
    completed: batchRuns.filter((item) => item.status === "completed").length,
    failed: batchRuns.filter((item) => item.status === "failed").length,
    running: batchRuns.filter((item) => item.status === "running" || item.status === "queued").length,
    pending: batchRuns.filter((item) => item.status === "pending").length,
  };
  const stageLabels: Record<string, string> = {
    initializing: "Initializing",
    agent_observations: "Agent observations",
    network_communication: "Network communication",
    evidence_assessment: "Evidence assessment",
    trust_updates: "Trust updates",
    decision_reconciliation: "Decision reconciliation",
    result_persistence: "Saving results",
  };
  return (
    <>
      <PageHeader title={runType === "simulation" ? "Simulation Lab" : "Experiment Analysis"} subtitle="Configure independent runs, monitor actual execution, and compare saved results." />
      <div className="content-grid run-grid">
        <Panel title="Run configuration">
          <form className="form-grid" onSubmit={onSubmit}>
            <label>Ticks per {runType}<input type="number" min={1} max={100} step={1} value={ticks} onChange={(event) => setTicks(Number(event.target.value))} /></label>
            <label>Number of {runType === "simulation" ? "simulations" : "experiments"}<input type="number" min={1} max={100} step={1} value={runCount} onChange={(event) => setRunCount(Number(event.target.value))} /></label>
            <label>Original seed<input type="number" min={0} max={2 ** 32 - 1} step={1} value={seed} onChange={(event) => setSeed(Number(event.target.value))} /></label>
            {runType === "simulation" && (
              <>
                <label>Total agents<input type="number" min={5} max={25} step={1} value={totalAgents} onChange={(event) => setTotalAgents(Number(event.target.value))} /></label>
                <label>Byzantine agents<input type="number" min={0} max={totalAgents} step={1} value={byzantineAgents} onChange={(event) => setByzantineAgents(Number(event.target.value))} /></label>
                <p className="table-footnote">Byzantine share: {totalAgents > 0 ? `${numberText((byzantineAgents / totalAgents) * 100)}%` : "N/A"}. Sensor types remain heterogeneous.</p>
                <p className="table-footnote">Selected agents send deterministic spoofed positions. SAFER evaluates the resulting evidence; this scenario does not guarantee Byzantine or collusion resistance.</p>
              </>
            )}
            <label className="checkbox-label"><input type="checkbox" checked={jamming} onChange={(event) => setJamming(event.target.checked)} /> Enable simulated jamming</label>
            <button className="button button-primary" disabled={!validConfiguration || createRuns.isPending}>
              {createRuns.isPending ? "Running batch…" : "Execute runs"}
            </button>
          </form>
          {createRuns.isError && (
            <>
              <ErrorState error={createRuns.error} />
              {createRuns.error instanceof ApiError && createRuns.error.details && (
                <ul className="error-text" aria-label="Request validation details">
                  {createRuns.error.details.map((detail, index) => (
                    <li key={`${detail.field}-${index}`}><strong>{detail.field}</strong>: {detail.message}</li>
                  ))}
                </ul>
              )}
            </>
          )}
          {!validConfiguration && <StateMessage kind="error">Enter whole numbers within the supported ranges. Byzantine agents cannot exceed total agents, and every effective seed must fit the supported range.</StateMessage>}
          <p className="table-footnote">Uses the SAFER mesh, trust, evidence and reconciliation scenario.</p>
          {runType === "experiment" && <p className="table-footnote">Research runs use the standard 10-agent scenario with one fixed Byzantine agent. Each run uses the original seed plus 1,000 for each subsequent run; the original and effective seeds are saved.</p>}
        </Panel>
        <Panel title="Batch status">
          {batchRuns.length === 0 ? <StateMessage kind="empty">No run batch submitted yet.</StateMessage> : (
            <>
              <div className="metric-grid">
                <MetricCard label="Completed" value={statusCounts.completed} />
                <MetricCard label="Failed" value={statusCounts.failed} />
                <MetricCard label="Running" value={statusCounts.running} />
                <MetricCard label="Pending" value={statusCounts.pending} />
                <MetricCard label="Overall progress" value={overallProgress === null ? "N/A" : percentText(overallProgress)} note="Based on backend-reported completed ticks" />
              </div>
              <div className="table-scroll"><table><thead><tr>
                <th>Run</th><th>Run ID</th><th>Effective seed</th><th>Status</th>
                <th>Progress</th><th>Current stage</th><th>Last update</th>
                <th>SAFER MAE</th><th>Baseline MAE</th>
              </tr></thead><tbody>
                {batchRuns.map((item) => <tr key={item.index}>
                  <td>{item.index}</td>
                  <td>{item.runId ?? "Not submitted"}</td>
                  <td>{item.seed}</td>
                  <td><StatusPill status={item.status} /></td>
                  <td>{item.progress ? `${item.progress.current_tick} / ${item.progress.total_ticks} ticks` : "N/A"}</td>
                  <td>{item.progress ? stageLabels[item.progress.stage] ?? item.progress.stage : "N/A"}</td>
                  <td>{item.progress?.updated_at ?? "N/A"}</td>
                  <td>{numberText(item.result?.safer_mae)}</td>
                  <td>{numberText(item.result?.arithmetic_mean_mae)}</td>
                </tr>)}
              </tbody></table></div>
              {batchRuns.some((item) => item.error || item.failureCode) && (
                <ul className="error-text">{batchRuns.filter((item) => item.error || item.failureCode).map((item) => (
                  <li key={item.index}>Run {item.index}: {item.error ?? item.failureCode}</li>
                ))}</ul>
              )}
              <div className="comparison-grid">
                <MetricCard label="Mean per-run SAFER MAE" value={numberText(metricMean("safer_mae"))} />
                <MetricCard label="Mean per-run arithmetic MAE" value={numberText(metricMean("arithmetic_mean_mae"))} />
              </div>
            </>
          )}
        </Panel>
      </div>
    </>
  );
}

function useRunHistory(key: string, path: string) {
  return useApiQuery<PageResponse<Row>>([key], path, {
    refetchInterval: (query) => {
      const data = query.state.data as PageResponse<Row> | undefined;
      return data?.items.some((item) => item.status === "queued" || item.status === "running")
        ? 1000
        : false;
    },
  });
}

function runProgressText(row: Row): string {
  const progress = row.progress as Row | null | undefined;
  if (!progress) return "N/A";
  return `${text(progress.current_tick)} / ${text(progress.total_ticks)} ticks · ${text(progress.stage)} · ${text(progress.updated_at)}`;
}

function completedTickCount(progress: RunSummary["progress"]): number {
  if (!progress) return 0;
  const tickCompleted = progress.stage === "decision_reconciliation"
    || progress.stage === "result_persistence";
  return Math.max(0, progress.current_tick - (tickCompleted ? 0 : 1));
}

export function SimulationPage() {
  const runs = useRunHistory("simulations", "/simulations?page=1&page_size=25");
  return (
    <>
      <RunConsole runType="simulation" />
      <Panel title="My Simulation History">
        {runs.isLoading ? <StateMessage kind="loading">Loading run history…</StateMessage> :
          runs.isError ? <ErrorState error={runs.error} /> :
            <DataTable rowKey="run_id" rows={runs.data?.items ?? []} columns={[
              { key: "run_id", label: "Simulation ID" },
              { key: "status", label: "Status", render: (row) => <StatusPill status={text(row.status)} /> },
              { key: "configuration", label: "Configuration", render: (row) => {
                const config = row.configuration as Row | undefined;
                if (!config) return "N/A";
                const total = typeof config.total_agents === "number" ? config.total_agents : 0;
                const byzantine = typeof config.byzantine_agents === "number" ? config.byzantine_agents : 0;
                const share = total > 0 ? ` (${numberText((byzantine / total) * 100)}%)` : "";
                return `${text(config.ticks)} ticks · ${text(config.total_agents)} agents · ${text(config.byzantine_agents)} Byzantine${share} · effective seed ${text(config.seed)} · original seed ${text(config.original_seed)} · jamming ${text(config.jamming_enabled)} · run ${text(config.run_index)} / ${text(config.run_count)}`;
              } },
              { key: "progress", label: "Backend progress", render: runProgressText },
              { key: "created_at", label: "Created" },
            ]} />}
      </Panel>
    </>
  );
}

export function ExperimentPage() {
  const runs = useRunHistory("experiments", "/experiments?page=1&page_size=25");
  return (
    <>
      <RunConsole runType="experiment" />
      <Panel title="My Experiment History">
        {runs.isLoading ? <StateMessage kind="loading">Loading experiments…</StateMessage> :
          runs.isError ? <ErrorState error={runs.error} /> :
            <DataTable rowKey="run_id" rows={runs.data?.items ?? []} columns={[
              { key: "run_id", label: "Experiment ID" },
              { key: "status", label: "Status", render: (row) => <StatusPill status={text(row.status)} /> },
              { key: "created_at", label: "Created" },
              { key: "configuration", label: "Seed / ticks", render: (row) => {
                const config = row.configuration as Row | undefined;
                return config
                  ? `effective ${text(config.seed)} · original ${text(config.original_seed)} · ${text(config.ticks)} ticks · ${text(config.total_agents)} agents · ${text(config.byzantine_agents)} Byzantine · jamming ${text(config.jamming_enabled)} · run ${text(config.run_index)} / ${text(config.run_count)}`
                  : "N/A";
              } },
              { key: "progress", label: "Backend progress", render: runProgressText },
            ]} />}
      </Panel>
    </>
  );
}

export function ReportsPage() {
  const reports = usePage<Row>("reports", "/reports?page=1&page_size=50");
  const profile = useApiQuery<Principal>(["principal"], "/auth/me");
  const [selectedReportId, setSelectedReportId] = useState<string | null>(null);
  const [auditSearch, setAuditSearch] = useState("");
  const reportDetails = useApiQuery<Row>(
    ["report-details", selectedReportId],
    `/reports/${encodeURIComponent(selectedReportId ?? "")}`,
    { enabled: selectedReportId !== null },
  );
  const { getAccessTokenSilently } = useNativeAuth();
  const download = useMutation({
    mutationFn: async ({ reportId, format }: { reportId: string; format: "csv" | "json" }) => {
      const token = await getAccessTokenSilently();
      return apiDownload(`/reports/${reportId}/export?format=${format}`, token);
    },
    onSuccess: (blob, variables) => {
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `safer-report.${variables.format}`;
      anchor.click();
      URL.revokeObjectURL(url);
    },
  });
  const reportItems = reports.data?.items ?? [];
  const visibleReports = profile.data?.role === "ADMINISTRATOR" && auditSearch.trim()
    ? reportItems.filter((report) => {
        const configuration = report.configuration as Row | undefined;
        return ["actor_id", "action", "target_id", "outcome"].some((field) => {
          const value = configuration?.[field];
          return typeof value === "string"
            && value.toLowerCase().includes(auditSearch.trim().toLowerCase());
        });
      })
    : reportItems;
  return (
    <>
      <PageHeader
        title="Reports"
        subtitle={
          profile.data?.role === "ADMINISTRATOR"
            ? "Organization administrative and audit reports."
            : "Completed results available to your account."
        }
      />
      <Panel title="Available completed reports">
        {profile.data?.role === "ADMINISTRATOR" && (
          <label className="search-field">Filter audit reports by actor, action, resource or outcome
            <input value={auditSearch} onChange={(event) => setAuditSearch(event.target.value)} />
          </label>
        )}
        {reports.isLoading ? <StateMessage kind="loading">Loading reports…</StateMessage> :
          reports.isError ? <ErrorState error={reports.error} /> :
            <div className="table-scroll"><table><thead><tr>
              <th>Report</th>
              <th>{profile.data?.role === "ADMINISTRATOR" ? "Category" : "Scenario"}</th>
              {profile.data?.role === "ADMINISTRATOR" && <><th>Actor</th><th>Action</th><th>Resource</th><th>Outcome</th></>}
              <th>Created</th>
              <th>Completed</th>
              <th>Details</th>
              {profile.data?.role === "RESEARCHER" && <th>Export</th>}
            </tr></thead><tbody>
              {visibleReports.map((report) => <tr key={text(report.report_id)}>
                <td>{text(report.report_id)}</td>
                <td>{text(profile.data?.role === "ADMINISTRATOR" ? report.category : report.run_type)}</td>
                {profile.data?.role === "ADMINISTRATOR" && <>
                  <td>{text((report.configuration as Row | undefined)?.actor_id)}</td>
                  <td>{text((report.configuration as Row | undefined)?.action)}</td>
                  <td>{text((report.configuration as Row | undefined)?.target_id)}</td>
                  <td>{text((report.configuration as Row | undefined)?.outcome)}</td>
                </>}
                <td>{text(report.created_at)}</td>
                <td>{text(report.completed_at)}</td>
                <td><button
                  className="button button-quiet"
                  aria-expanded={selectedReportId === text(report.report_id)}
                  onClick={() => setSelectedReportId(
                    selectedReportId === text(report.report_id) ? null : text(report.report_id),
                  )}
                >
                  {selectedReportId === text(report.report_id) ? "Hide Details" : "View Details"}
                </button></td>
                {profile.data?.role === "RESEARCHER" && <td className="button-row">
                  <button className="button button-quiet" disabled={download.isPending} onClick={() => download.mutate({ reportId: text(report.report_id), format: "csv" })}>CSV</button>
                  <button className="button button-quiet" disabled={download.isPending} onClick={() => download.mutate({ reportId: text(report.report_id), format: "json" })}>JSON</button>
                </td>}
              </tr>)}
            </tbody></table></div>}
        {!reports.isLoading && !reports.isError && visibleReports.length === 0 && (
          <StateMessage kind="empty">
            {auditSearch.trim() && profile.data?.role === "ADMINISTRATOR"
              ? "No audit reports match this filter."
              : "No completed reports are available."}
          </StateMessage>
        )}
        {download.isError && <ErrorState error={download.error} />}
        <p className="table-footnote">
          {profile.data?.role === "ADMINISTRATOR"
            ? "Administrative reports are limited to this organization."
            : "Reports contain completed results for your account."}
        </p>
      </Panel>
      {selectedReportId !== null && (
        <Panel title="Report details">
          {reportDetails.isLoading ? <StateMessage kind="loading">Loading report details…</StateMessage> :
            reportDetails.isError ? <ErrorState error={reportDetails.error} /> :
              reportDetails.data && (
                <>
                  <div className="report-summary">
                    <strong>{text(reportDetails.data.report_id)}</strong>
                    <span>{reportFieldLabel(text(reportDetails.data.run_type))}</span>
                    <span>Created {text(reportDetails.data.created_at)}</span>
                    <span>Completed {text(reportDetails.data.completed_at)}</span>
                  </div>
                  {reportDetails.data.configuration !== undefined && (
                    <section className="report-section">
                      <h3>Configuration</h3>
                      <ReportData value={reportDetails.data.configuration} />
                    </section>
                  )}
                  {reportDetails.data.result !== null && reportDetails.data.result !== undefined ? (
                    <section className="report-section">
                      <h3>Results</h3>
                      <ReportData value={reportDetails.data.result} />
                    </section>
                  ) : reportDetails.data.run_type === "administrative" ? (
                    <p className="table-footnote">This administrative report contains audit information only.</p>
                  ) : (
                    <p className="table-footnote">No result data is available for this report.</p>
                  )}
                </>
              )}
        </Panel>
      )}
    </>
  );
}

export function SettingsPage() {
  const profile = useApiQuery<Principal>(["principal"], "/auth/me");
  const isAdmin = profile.data?.role === "ADMINISTRATOR";
  const users = usePage<Row>("admin-users", "/admin/users?page=1&page_size=100", isAdmin);
  const { getAccessTokenSilently } = useNativeAuth();
  const client = useQueryClient();
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<UserRole>("RESEARCHER");
  const [invitationToken, setInvitationToken] = useState<string | null>(null);
  const invite = useMutation({
    mutationFn: async () => {
      const token = await getAccessTokenSilently();
      return apiRequest<Row>("/admin/users/invitations", token, {
        method: "POST",
        body: JSON.stringify({ email, role }),
      });
    },
    onSuccess: async (invitation: Row) => {
      setEmail("");
      setInvitationToken(typeof invitation.invitation_token === "string" ? invitation.invitation_token : null);
      await client.invalidateQueries({ queryKey: ["admin-users"] });
    },
  });
  const updateAccount = useMutation({
    mutationFn: async ({ userId, key, value }: { userId: string; key: "role" | "status"; value: string }) => {
      const token = await getAccessTokenSilently();
      const body = key === "role" ? { role: value } : { status: value };
      return apiRequest<Row>(`/admin/users/${userId}/${key}`, token, { method: "PATCH", body: JSON.stringify(body) });
    },
    onSuccess: async () => client.invalidateQueries({ queryKey: ["admin-users"] }),
  });
  const resetPassword = useMutation({
    mutationFn: async (userId: string) => {
      const token = await getAccessTokenSilently();
      return apiRequest<Row>(`/admin/users/${userId}/password-reset`, token, { method: "POST" });
    },
    onSuccess: (reset: Row) => {
      setInvitationToken(typeof reset.invitation_token === "string" ? reset.invitation_token : null);
    },
  });
  const seedDemo = useMutation({
    mutationFn: async () => {
      const token = await getAccessTokenSilently();
      return apiRequest<Row>("/admin/demo/seed", token, { method: "POST" });
    },
    onSuccess: async () => client.invalidateQueries(),
  });
  const resetDemo = useMutation({
    mutationFn: async () => {
      const token = await getAccessTokenSilently();
      return apiRequest<Row>("/admin/demo/reset", token, { method: "POST" });
    },
    onSuccess: async () => client.invalidateQueries(),
  });

  return (
    <>
      <PageHeader title="Security & Access" subtitle="Manage your account and, if authorized, team access." />
      {profile.isError ? <ErrorState error={profile.error} /> : profile.data && (
        <Panel title="Current account">
          <div className="profile-grid"><span>Email</span><strong>{profile.data.email}</strong><span>Role</span><strong>{roleLabel(profile.data.role)}</strong><span>Organization</span><strong>{profile.data.organization_id}</strong></div>
        </Panel>
      )}
      {isAdmin && (
        <>
          <Panel title="Demonstration Data">
            <p className="muted">Load realistic, synthetic SAFER scenarios for a guided presentation. Real application records are preserved.</p>
            <div className="button-row">
              <button className="button button-primary" disabled={seedDemo.isPending} onClick={() => seedDemo.mutate()}>
                {seedDemo.isPending ? "Loading demonstration…" : "Load demonstration data"}
              </button>
              <button
                className="button button-quiet"
                disabled={resetDemo.isPending}
                onClick={() => {
                  if (window.confirm("Reset only SAFER demonstration data?")) resetDemo.mutate();
                }}
              >
                {resetDemo.isPending ? "Resetting…" : "Reset demonstration data"}
              </button>
            </div>
            {seedDemo.isError && <ErrorState error={seedDemo.error} />}
            {resetDemo.isError && <ErrorState error={resetDemo.error} />}
            {seedDemo.isSuccess && <StateMessage kind="empty">Demonstration data loaded successfully.</StateMessage>}
            {resetDemo.isSuccess && <StateMessage kind="empty">Demonstration data reset successfully.</StateMessage>}
          </Panel>
          <Panel title="User Management">
          <form className="invite-form" onSubmit={(event) => { event.preventDefault(); invite.mutate(); }}>
            <label>Email<input type="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
            <label>Role<select value={role} onChange={(event) => setRole(event.target.value as UserRole)}>
              <option value="OPERATIONS_CONTROLLER">Operations controller</option>
              <option value="SECURITY_ANALYST">Security analyst</option>
              <option value="RESEARCHER">Researcher</option>
            </select></label>
            <button className="button button-primary" disabled={invite.isPending}>Send access invitation</button>
          </form>
          {invite.isError && <ErrorState error={invite.error} />}
          {invitationToken && (
            <StateMessage kind="empty">
              Account activation code created. Share it securely with the user: {invitationToken}
            </StateMessage>
          )}
          {invite.isSuccess && !invitationToken && <StateMessage kind="empty">The access invitation was created.</StateMessage>}
          {updateAccount.isError && <ErrorState error={updateAccount.error} />}
          {updateAccount.isSuccess && <StateMessage kind="empty">The account was updated.</StateMessage>}
          {resetPassword.isError && <ErrorState error={resetPassword.error} />}
          {users.isLoading ? <StateMessage kind="loading">Loading accounts…</StateMessage> :
            users.isError ? <ErrorState error={users.error} /> :
              <div className="table-scroll"><table><thead><tr><th>Email</th><th>Role</th><th>Status</th><th>Actions</th></tr></thead><tbody>
                {(users.data?.items ?? []).map((user) => {
                  const userId = text(user.user_id);
                  const isOwnAccount = typeof user.email === "string"
                    && user.email.toLowerCase() === profile.data?.email.toLowerCase();
                  return <tr key={userId}>
                    <td>{text(user.email)}</td>
                    <td><select
                      aria-label={`Role for ${text(user.email)}`}
                      value={text(user.role)}
                      disabled={isOwnAccount || updateAccount.isPending}
                      onChange={(event) => updateAccount.mutate({ userId, key: "role", value: event.target.value })}
                    >
                      <option value="ADMINISTRATOR" disabled>Administrator</option>
                      <option value="OPERATIONS_CONTROLLER">Operations controller</option>
                      <option value="SECURITY_ANALYST">Security analyst</option>
                      <option value="RESEARCHER">Researcher</option>
                    </select></td>
                    <td><StatusPill status={text(user.status)} /></td>
                    <td>
                      <button
                        className="button button-quiet"
                        disabled={isOwnAccount || updateAccount.isPending}
                        onClick={() => updateAccount.mutate({ userId, key: "status", value: user.status === "disabled" ? "active" : "disabled" })}
                      >{user.status === "disabled" ? "Enable" : "Disable"}</button>
                      <button className="button button-quiet" disabled={isOwnAccount || resetPassword.isPending} onClick={() => resetPassword.mutate(userId)}>Create setup code</button>
                    </td>
                  </tr>;
                })}
              </tbody></table></div>}
        </Panel>
        </>
      )}
    </>
  );
}
