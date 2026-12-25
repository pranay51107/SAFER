import { useState, type FormEvent, type ReactNode } from "react";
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
import { apiDownload, apiRequest, newIdempotencyKey } from "../services/api";
import { useNativeAuth } from "../components/AuthProvider";
import type { PageResponse, Principal, RunSummary, SimulationResult, UserRole } from "../types/api";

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

function usePage<T extends Row>(key: string, path: string, enabled = true) {
  return useApiQuery<PageResponse<T>>([key], path, { enabled });
}

function RecordsPage({
  title,
  subtitle,
  path,
  keyName,
  columns,
}: {
  title: string;
  subtitle: string;
  path: string;
  keyName: string;
  columns: Array<{ key: string; label: string; render?: (row: Row) => ReactNode }>;
}) {
  const query = usePage<Row>(keyName, path);
  return (
    <>
      <PageHeader title={title} subtitle={subtitle} />
      <Panel title="Available Information">
        {query.isLoading ? <StateMessage kind="loading">Loading records…</StateMessage> :
          query.isError ? <ErrorState error={query.error} /> :
            <DataTable columns={columns} rows={query.data?.items ?? []} rowKey={columns[0]?.key ?? "id"} />}
        <p className="table-footnote">{query.data?.total ?? 0} results available to this account</p>
      </Panel>
    </>
  );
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
  const metrics = query.data?.metrics as Record<string, unknown> | null | undefined;
  const mesh = metrics?.mesh_metrics as Record<string, unknown> | undefined;
  const trustAverage = typeof query.data?.mean_trust === "number" ? query.data.mean_trust : null;
  return (
    <>
      <PageHeader title="Operations Overview" subtitle="A summary of your simulations and latest completed results." />
      {query.isLoading ? <StateMessage kind="loading">Loading your latest results…</StateMessage> :
        query.isError ? <ErrorState error={query.error} /> : (
          <>
            <div className="metric-grid">
              <MetricCard label="Completed simulations" value={text(query.data?.completed_run_count)} note="Available to your account" />
              <MetricCard label="Mean trust" value={trustAverage === null ? "N/A" : trustAverage.toFixed(3)} note="Latest completed run" />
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
                <p className="table-footnote">N/A means this simulation did not produce a valid estimate.</p>
              </Panel>
              <Panel title="Latest run">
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
  return <RecordsPage title="Agent Network" subtitle="Sensor identities and positions from your completed simulations." path="/agents?page=1&page_size=100" keyName="agents" columns={[
    { key: "agent_id", label: "Agent ID" },
    { key: "sensor_type", label: "Sensor" },
    { key: "position", label: "Position", render: (row) => Array.isArray(row.position) ? row.position.map(numberText).join(", ") : "N/A" },
    { key: "communication_range", label: "Comm. range", render: (row) => numberText(row.communication_range) },
  ]} />;
}

export function TrustPage() {
  const query = usePage<Row>("trust-history", "/trust/history?page=1&page_size=100");
  const chartData = (query.data?.items ?? []).map((row) => ({
    agent_id: text(row.agent_id),
    trust: typeof row.trust === "number" ? row.trust : null,
  })).filter((row) => row.trust !== null);
  return (
    <>
      <PageHeader title="Trust Assessment" subtitle="Measured agent trust and eligibility from completed simulations." />
      <div className="content-grid">
        <Panel title="Trust by agent">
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
              ) : <StateMessage kind="empty">No measured trust snapshots are available.</StateMessage>}
        </Panel>
        <Panel title="Trust snapshots">
          {query.isLoading ? <StateMessage kind="loading">Loading…</StateMessage> :
            query.isError ? <ErrorState error={query.error} /> :
              <DataTable rowKey="run_id" rows={query.data?.items ?? []} columns={[
                { key: "agent_id", label: "Agent" },
                { key: "trust", label: "Measured trust", render: (row) => numberText(row.trust) },
                { key: "eligibility", label: "Eligibility" },
                { key: "timestamp", label: "Run completed" },
              ]} />}
          <p className="table-footnote">Snapshots are final trust states per completed run, not per-event history.</p>
        </Panel>
      </div>
    </>
  );
}

export function EvidencePage() {
  return <RecordsPage title="Evidence Analysis" subtitle="Accepted observations and their recorded sensor sources." path="/evidence?page=1&page_size=100" keyName="evidence" columns={[
    { key: "id", label: "Evidence ID" },
    { key: "reporting_agent_id", label: "Source agent" },
    { key: "evidence_type", label: "Type" },
    { key: "metadata", label: "Sensor", render: (row) => text((row.metadata as Row | undefined)?.sensor_type) },
    { key: "timestamp", label: "Timestamp" },
    { key: "lineage_ids", label: "Lineage count", render: (row) => Array.isArray(row.lineage_ids) ? row.lineage_ids.length : "N/A" },
  ]} />;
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
      <PageHeader title="Consensus & Fusion" subtitle="Estimated accuracy compared with the arithmetic baseline." />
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
            <p className="table-footnote">Metrics are shown only when the simulation produced a valid estimate.</p>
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
            <MetricCard label="Packet loss" value={percentText(values?.packet_loss_ratio)} />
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
  return <RecordsPage title="Decision Intelligence" subtitle="Reconciliation outcomes from your completed simulations." path="/decisions?page=1&page_size=100" keyName="decisions" columns={[
    { key: "decision_id", label: "Decision ID" },
    { key: "logical_timestamp", label: "Timestamp" },
    { key: "status", label: "Decision status" },
    { key: "estimate", label: "Estimate", render: (row) => numberText(row.estimate) },
    { key: "uncertainty", label: "Uncertainty", render: (row) => numberText(row.uncertainty) },
    { key: "contributing_evidence_ids", label: "Accepted evidence", render: (row) => Array.isArray(row.contributing_evidence_ids) ? row.contributing_evidence_ids.length : "N/A" },
    { key: "excluded", label: "Excluded evidence", render: (row) => Array.isArray(row.excluded) ? row.excluded.length : "N/A" },
  ]} />;
}

function RunConsole({ runType }: { runType: "simulation" | "experiment" }) {
  const { getAccessTokenSilently } = useNativeAuth();
  const [ticks, setTicks] = useState(10);
  const [seed, setSeed] = useState(42);
  const [jamming, setJamming] = useState(true);
  const [run, setRun] = useState<RunSummary | null>(null);
  const path = runType === "simulation" ? "/simulations" : "/experiments";
  const queryClient = useQueryClient();
  const createRun = useMutation({
    mutationFn: async () => {
      const token = await getAccessTokenSilently();
      return apiRequest<RunSummary>(path, token, {
        method: "POST",
        headers: { "Idempotency-Key": newIdempotencyKey() },
        body: JSON.stringify({ ticks, seed, jamming_enabled: jamming }),
      });
    },
    onSuccess: async (created) => {
      setRun(created);
      await queryClient.invalidateQueries({ queryKey: [runType === "simulation" ? "simulations" : "experiments"] });
    },
  });
  const statusPath = run
    ? runType === "simulation" ? `/simulations/${run.run_id}/status` : `/experiments/${run.run_id}/status`
    : path;
  const statusQuery = useApiQuery<RunSummary>(["run-status", run?.run_id], statusPath, {
    enabled: Boolean(run),
    refetchInterval: (query) => {
      const current = query.state.data as RunSummary | undefined;
      return current && ["completed", "failed"].includes(current.status) ? false : 1200;
    },
  });
  const resultPath = run ? `${path}/${run.run_id}/results` : path;
  const resultsQuery = useApiQuery<SimulationResult>(["run-result", run?.run_id], resultPath, {
    enabled: statusQuery.data?.status === "completed",
  });
  const result = resultsQuery.data?.result;
  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    createRun.mutate();
  };
  return (
    <>
      <PageHeader title={runType === "simulation" ? "Simulation Lab" : "Experiment Analysis"} subtitle="Configure and run a new scenario, then review its actual results." />
      <div className="content-grid run-grid">
        <Panel title="Run configuration">
          <form className="form-grid" onSubmit={onSubmit}>
            <label>Ticks<input type="number" min={1} max={100} value={ticks} onChange={(event) => setTicks(Number(event.target.value))} /></label>
            <label>Seed<input type="number" min={0} value={seed} onChange={(event) => setSeed(Number(event.target.value))} /></label>
            <label className="checkbox-label"><input type="checkbox" checked={jamming} onChange={(event) => setJamming(event.target.checked)} /> Enable simulated jamming</label>
            <button className="button button-primary" disabled={createRun.isPending || (statusQuery.data && !["completed", "failed"].includes(statusQuery.data.status))}>
              {createRun.isPending ? "Submitting…" : "Execute run"}
            </button>
          </form>
          {createRun.isError && <ErrorState error={createRun.error} />}
          <p className="table-footnote">Uses the SAFER mesh, trust, evidence and reconciliation scenario.</p>
        </Panel>
        <Panel title="Run status">
          {!run ? <StateMessage kind="empty">No simulation submitted yet.</StateMessage> :
            statusQuery.isError ? <ErrorState error={statusQuery.error} /> :
              statusQuery.isLoading ? <StateMessage kind="loading">Waiting for run status…</StateMessage> :
                <div className="run-status">
                  <p className="large-value">{run.run_id}</p>
                  <StatusPill status={statusQuery.data?.status} />
                  {statusQuery.data?.failure_code && <p className="error-text">The scenario could not complete. Please retry.</p>}
                </div>}
        </Panel>
      </div>
      {run && statusQuery.data?.status === "completed" && (
        <Panel title={runType === "simulation" ? "Actual completed-run results" : "Actual completed-experiment results"}>
          {resultsQuery.isLoading ? <StateMessage kind="loading">Loading results…</StateMessage> :
            resultsQuery.isError ? <ErrorState error={resultsQuery.error} /> :
              <div className="metric-grid">
                <MetricCard label="SAFER MAE" value={numberText(result?.safer_mae)} />
                <MetricCard label="SAFER RMSE" value={numberText(result?.safer_rmse)} />
                <MetricCard label="Baseline MAE" value={numberText(result?.arithmetic_mean_mae)} />
                <MetricCard label="Valid estimates" value={numberText(result?.safer_valid_estimate_count)} />
              </div>}
        </Panel>
      )}
    </>
  );
}

export function SimulationPage() {
  const runs = usePage<Row>("simulations", "/simulations?page=1&page_size=25");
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
                return config ? `${text(config.ticks)} ticks · seed ${text(config.seed)} · jamming ${text(config.jamming_enabled)}` : "N/A";
              } },
              { key: "created_at", label: "Created" },
            ]} />}
      </Panel>
    </>
  );
}

export function ExperimentPage() {
  const runs = usePage<Row>("experiments", "/experiments?page=1&page_size=25");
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
                return config ? `${text(config.seed)} / ${text(config.ticks)}` : "N/A";
              } },
            ]} />}
      </Panel>
    </>
  );
}

export function ReportsPage() {
  const reports = usePage<Row>("reports", "/reports?page=1&page_size=50");
  const profile = useApiQuery<Principal>(["principal"], "/auth/me");
  const { getAccessTokenSilently } = useNativeAuth();
  const download = useMutation({
    mutationFn: async (reportId: string) => {
      const token = await getAccessTokenSilently();
      return apiDownload(`/reports/${reportId}/export?format=csv`, token);
    },
    onSuccess: (blob) => {
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "safer-report.csv";
      anchor.click();
      URL.revokeObjectURL(url);
    },
  });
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
        {reports.isLoading ? <StateMessage kind="loading">Loading reports…</StateMessage> :
          reports.isError ? <ErrorState error={reports.error} /> :
            <div className="table-scroll"><table><thead><tr>
              <th>Report</th>
              <th>{profile.data?.role === "ADMINISTRATOR" ? "Category" : "Scenario"}</th>
              {profile.data?.role === "ADMINISTRATOR" && <><th>Action</th><th>Outcome</th></>}
              <th>Created</th>
              <th>Completed</th>
              {profile.data?.role === "RESEARCHER" && <th>Export</th>}
            </tr></thead><tbody>
              {(reports.data?.items ?? []).map((report) => <tr key={text(report.report_id)}>
                <td>{text(report.report_id)}</td>
                <td>{text(profile.data?.role === "ADMINISTRATOR" ? report.category : report.run_type)}</td>
                {profile.data?.role === "ADMINISTRATOR" && <><td>{text((report.configuration as Row | undefined)?.action)}</td><td>{text((report.configuration as Row | undefined)?.outcome)}</td></>}
                <td>{text(report.created_at)}</td>
                <td>{text(report.completed_at)}</td>
                {profile.data?.role === "RESEARCHER" && <td><button className="button button-quiet" disabled={download.isPending} onClick={() => download.mutate(text(report.report_id))}>CSV</button></td>}
              </tr>)}
            </tbody></table></div>}
        {download.isError && <ErrorState error={download.error} />}
        <p className="table-footnote">
          {profile.data?.role === "ADMINISTRATOR"
            ? "Administrative reports are limited to this organization."
            : "Reports contain completed results for your account."}
        </p>
      </Panel>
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
  });
  const resetDemo = useMutation({
    mutationFn: async () => {
      const token = await getAccessTokenSilently();
      return apiRequest<Row>("/admin/demo/reset", token, { method: "POST" });
    },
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
          {users.isLoading ? <StateMessage kind="loading">Loading accounts…</StateMessage> :
            users.isError ? <ErrorState error={users.error} /> :
              <div className="table-scroll"><table><thead><tr><th>Email</th><th>Role</th><th>Status</th><th>Actions</th></tr></thead><tbody>
                {(users.data?.items ?? []).map((user) => {
                  const userId = text(user.user_id);
                  return <tr key={userId}>
                    <td>{text(user.email)}</td>
                    <td><select aria-label={`Role for ${text(user.email)}`} value={text(user.role)} onChange={(event) => updateAccount.mutate({ userId, key: "role", value: event.target.value })}>
                      <option value="OPERATIONS_CONTROLLER">Operations controller</option>
                      <option value="SECURITY_ANALYST">Security analyst</option>
                      <option value="RESEARCHER">Researcher</option>
                    </select></td>
                    <td><StatusPill status={text(user.status)} /></td>
                    <td>
                      <button className="button button-quiet" onClick={() => updateAccount.mutate({ userId, key: "status", value: user.status === "disabled" ? "active" : "disabled" })}>{user.status === "disabled" ? "Enable" : "Disable"}</button>
                      <button className="button button-quiet" disabled={resetPassword.isPending} onClick={() => resetPassword.mutate(userId)}>Create setup code</button>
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
