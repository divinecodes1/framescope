"use client";

import { useEffect, useMemo, useState } from "react";
import {
  CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Scatter, Tooltip, XAxis, YAxis,
} from "recharts";
import { get, METRIC_LABEL, type Trend, type Values } from "@/lib/api";

// One chart per scenario (small multiples) instead of many colours in one chart:
// the mean per driver is the line, individual runs are the dots.
export default function TrendsPage() {
  const [values, setValues] = useState<Values | null>(null);
  const [metric, setMetric] = useState("low_1pct_fps");
  const [game, setGame] = useState("");
  const [trend, setTrend] = useState<Trend | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showTable, setShowTable] = useState(false);

  useEffect(() => { get<Values>("/values").then(setValues).catch((e) => setError(String(e))); }, []);
  useEffect(() => {
    setTrend(null);
    get<Trend>(`/trend?field=driver&metric=${metric}${game ? `&game=${encodeURIComponent(game)}` : ""}`)
      .then(setTrend).catch((e) => setError(String(e)));
  }, [metric, game]);

  const scenarios = useMemo(() => Object.entries(trend ?? {}).sort(([a], [b]) => a.localeCompare(b)), [trend]);

  return (
    <>
      <h1>Trends across drivers</h1>
      <p className="sub">Line = mean per driver; dots = individual runs; dashed marker = PELT change point at that driver.</p>
      <div className="filters">
        <label>Metric
          <select value={metric} onChange={(e) => setMetric(e.target.value)}>
            {(values?.metrics ?? Object.keys(METRIC_LABEL)).map((m) => <option key={m} value={m}>{METRIC_LABEL[m] ?? m}</option>)}
          </select>
        </label>
        <label>Game
          <select value={game} onChange={(e) => setGame(e.target.value)}>
            <option value="">All games</option>
            {values?.game.map((g) => <option key={g}>{g}</option>)}
          </select>
        </label>
        <label className="small" style={{ flexDirection: "row", alignItems: "center" }}>
          <input type="checkbox" checked={showTable} onChange={(e) => setShowTable(e.target.checked)} /> table view
        </label>
      </div>
      {error && <p style={{ color: "var(--critical)" }}>⚠ {error}</p>}
      {!trend && !error && <p className="muted">Loading…</p>}

      <div className="grid2">
        {scenarios.map(([scenario, d]) => {
          const line = d.points.map((p) => ({ driver: String(p.driver), mean: p.mean }));
          const dots = d.points.flatMap((p) => p.runs.map((r) => ({ driver: String(p.driver), run: r })));
          return (
            <div className="card" key={scenario}>
              <h2 style={{ fontSize: 13 }}>{scenario.replace(/\s\|\s/g, " · ")}</h2>
              {showTable ? (
                <table>
                  <thead><tr><th>Driver</th><th className="num">Mean</th><th>Runs</th></tr></thead>
                  <tbody>
                    {d.points.map((p) => (
                      <tr key={String(p.driver)}>
                        <td>{String(p.driver)}{d.change_points.includes(String(p.driver)) ? " ⟂ change" : ""}</td>
                        <td className="num">{p.mean.toFixed(1)}</td>
                        <td className="small muted">{p.runs.map((r) => r.toFixed(1)).join(", ")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <ResponsiveContainer width="100%" height={220}>
                  <ComposedChart margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
                    <CartesianGrid stroke="var(--grid)" vertical={false} />
                    <XAxis dataKey="driver" type="category" allowDuplicatedCategory={false}
                           tick={{ fill: "var(--text-secondary)", fontSize: 12 }} stroke="var(--border)" />
                    <YAxis tick={{ fill: "var(--text-secondary)", fontSize: 12 }} stroke="var(--border)" width={44}
                           domain={["auto", "auto"]} />
                    <Tooltip
                      cursor={{ stroke: "var(--text-muted)", strokeDasharray: "3 3" }}
                      content={({ active, payload, label }) =>
                        active && payload?.length ? (
                          <div className="tooltip">
                            <div><strong>Driver {String(label ?? payload[0].payload.driver)}</strong></div>
                            {payload.map((p, i) => (
                              <div key={i}>{p.name === "mean" ? "Mean" : "Run"}: {Number(p.value).toFixed(2)}</div>
                            ))}
                          </div>
                        ) : null}
                    />
                    {d.change_points.map((cp) => (
                      <ReferenceLine key={cp} x={cp} stroke="var(--critical)" strokeDasharray="4 3"
                                     label={{ value: "change", fill: "var(--text-secondary)", fontSize: 11, position: "top" }} />
                    ))}
                    <Scatter data={dots} dataKey="run" name="run" fill="var(--series-1)" fillOpacity={0.35} />
                    <Line data={line} dataKey="mean" name="mean" stroke="var(--series-1)" strokeWidth={2}
                          dot={{ r: 4, fill: "var(--series-1)", stroke: "var(--surface-1)", strokeWidth: 2 }}
                          isAnimationActive={false} />
                  </ComposedChart>
                </ResponsiveContainer>
              )}
              <p className="small muted" style={{ margin: 0 }}>{METRIC_LABEL[metric] ?? metric}</p>
            </div>
          );
        })}
      </div>
    </>
  );
}
