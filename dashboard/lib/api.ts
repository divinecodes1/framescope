export const API = process.env.NEXT_PUBLIC_FRAMESCOPE_API ?? "http://localhost:8000";

export type Verdict = "regression" | "improvement" | "no_change" | "inconclusive";

export interface Evidence {
  id: string;
  scenario: string;
  metric: string;
  baseline: string;
  candidate: string;
  baseline_value: number;
  candidate_value: number;
  delta_pct: number;
  ci_low: number;
  ci_high: number;
  p_value: number;
  p_adj: number;
  method: string;
  n_baseline_runs: number;
  n_candidate_runs: number;
  verdict: Verdict;
  baseline_capture_ids: string[];
  candidate_capture_ids: string[];
}

export interface Claim {
  statement: string;
  evidence_ids: string[];
  severity: "high" | "medium" | "low" | "info";
  grounded: boolean;
  problems: string[];
}

export interface Summary {
  headline: string;
  claims: Claim[];
  recommended_actions: string[];
  caveats: string[];
  generated_by: string;
  grounding_rate: number;
}

export interface Analysis {
  id: number;
  created_at: string;
  field: string;
  baseline: string;
  candidate: string;
  evidence: Evidence[];
  summary: Summary;
}

export interface Values {
  game: string[];
  driver: string[];
  patch: string[];
  preset: string[];
  resolution: string[];
  gpu: string[];
  metrics: string[];
  any_synthetic: boolean;
}

export interface TrendPoint {
  [field: string]: string | number | number[];
  mean: number;
  runs: number[];
}

export type Trend = Record<string, { points: TrendPoint[]; change_points: string[] }>;

export async function get<T>(path: string): Promise<T> {
  const r = await fetch(`${API}${path}`, { cache: "no-store" });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json() as Promise<T>;
}

export async function post<T>(path: string, body: unknown): Promise<T> {
  const r = await fetch(`${API}${path}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json() as Promise<T>;
}

export const METRIC_LABEL: Record<string, string> = {
  avg_fps: "Average FPS",
  low_1pct_fps: "1% low FPS",
  low_01pct_fps: "0.1% low FPS",
  p99_ft_ms: "p99 frametime (ms)",
  stutters_per_min: "Stutters / min",
};
