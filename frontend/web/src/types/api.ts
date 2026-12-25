export type UserRole =
  | "OPERATIONS_CONTROLLER"
  | "SECURITY_ANALYST"
  | "RESEARCHER"
  | "ADMINISTRATOR";

export interface Principal {
  subject: string;
  email: string;
  role: UserRole;
  organization_id: string;
}

export interface PageResponse<T> {
  items: T[];
  page: number;
  page_size: number;
  total: number;
  availability?: string;
}

export interface RunSummary {
  run_id: string;
  status: "queued" | "running" | "completed" | "failed";
  created_at: string;
  updated_at: string;
  configuration: {
    ticks: number;
    seed: number;
    jamming_enabled: boolean;
  };
  failure_code?: string | null;
}

export interface SimulationResult {
  run_id: string;
  status: string;
  result: {
    seed: number;
    ticks: number;
    jamming_enabled: boolean;
    mesh_metrics: Record<string, number>;
    trust_states: Record<string, { expected_trust: number; eligibility: string }>;
    agents: Array<Record<string, unknown>>;
    evidence: Array<Record<string, unknown>>;
    validations: Array<Record<string, unknown>>;
    decisions: Array<Record<string, unknown>>;
    safer_mae: number | null;
    safer_rmse: number | null;
    safer_valid_estimate_count: number;
    arithmetic_mean_mae: number | null;
    arithmetic_mean_rmse: number | null;
  } | null;
  failure_code?: string | null;
}

export interface ApiErrorShape {
  error: string;
  message: string;
  request_id?: string | null;
}
