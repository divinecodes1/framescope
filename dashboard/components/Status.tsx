import type { Verdict } from "@/lib/api";

// Status colours always ship with an icon + label, never colour alone.
const STYLE: Record<Verdict, { color: string; icon: string; label: string }> = {
  regression: { color: "var(--critical)", icon: "▼", label: "Regression" },
  inconclusive: { color: "var(--warning)", icon: "?", label: "Inconclusive" },
  improvement: { color: "var(--good)", icon: "▲", label: "Improvement" },
  no_change: { color: "var(--text-muted)", icon: "–", label: "No change" },
};

export function VerdictBadge({ verdict }: { verdict: Verdict }) {
  const s = STYLE[verdict];
  return (
    <span className="status">
      <span className="dot" style={{ background: s.color }} aria-hidden />
      <span aria-hidden>{s.icon}</span>
      {s.label}
    </span>
  );
}

/** Inline CI bar: the interval for the % change, with zero marked. Range is clamped to ±range. */
export function CiBar({ lo, hi, point, range = 50 }: { lo: number; hi: number; point: number; range?: number }) {
  const w = 140;
  const x = (v: number) => ((Math.max(-range, Math.min(range, v)) + range) / (2 * range)) * w;
  return (
    <svg width={w} height={14} role="img" aria-label={`95% CI ${lo.toFixed(1)}% to ${hi.toFixed(1)}%`}>
      <line x1={x(0)} x2={x(0)} y1={0} y2={14} stroke="var(--text-muted)" strokeWidth={1} />
      <line x1={x(lo)} x2={x(hi)} y1={7} y2={7} stroke="var(--text-secondary)" strokeWidth={2} strokeLinecap="round" />
      <circle cx={x(point)} cy={7} r={4} fill="var(--series-1)" stroke="var(--surface-1)" strokeWidth={2} />
    </svg>
  );
}
