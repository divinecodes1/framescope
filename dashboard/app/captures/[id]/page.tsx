"use client";

import { use, useEffect, useState } from "react";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { get, METRIC_LABEL } from "@/lib/api";

interface CaptureRow {
  id: string; game: string; driver: string; preset: string; resolution: string; gpu: string; run: number;
  synthetic: boolean; n_frames: number; duration_s: number; application: string; metrics: Record<string, number>;
}

export default function CapturePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [frames, setFrames] = useState<{ t: number; ft: number }[] | null>(null);
  const [meta, setMeta] = useState<CaptureRow | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    get<{ t: number; ft: number }[]>(`/captures/${id}/frames?max_points=3000`).then(setFrames).catch((e) => setError(String(e)));
    get<CaptureRow[]>("/captures").then((rows) => setMeta(rows.find((r) => r.id === id) ?? null)).catch(() => {});
  }, [id]);

  return (
    <>
      <h1>Capture <code>{id}</code></h1>
      {meta && (
        <p className="sub">
          {meta.game} · driver {meta.driver} · {meta.preset} · {meta.resolution} · {meta.gpu} · run {meta.run} ·{" "}
          {meta.n_frames.toLocaleString()} frames over {meta.duration_s.toFixed(1)} s
          {meta.synthetic && <strong> · SYNTHETIC</strong>}
        </p>
      )}
      {error && <p style={{ color: "var(--critical)" }}>⚠ {error}</p>}

      {meta && (
        <div className="card">
          <table>
            <tbody>
              <tr>{Object.keys(METRIC_LABEL).map((k) => <th key={k} className="num">{METRIC_LABEL[k]}</th>)}</tr>
              <tr>{Object.keys(METRIC_LABEL).map((k) => <td key={k} className="num">{meta.metrics[k]?.toFixed(2)}</td>)}</tr>
            </tbody>
          </table>
        </div>
      )}

      <div className="card">
        <h2>Frametime (ms)</h2>
        <p className="small muted">Downsampled for display by keeping the slowest frame of each bucket, so hitches stay visible.</p>
        {frames && (
          <ResponsiveContainer width="100%" height={320}>
            <LineChart data={frames} margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
              <CartesianGrid stroke="var(--grid)" vertical={false} />
              <XAxis dataKey="t" type="number" domain={["dataMin", "dataMax"]} tickFormatter={(v) => `${Math.round(v)}s`}
                     tick={{ fill: "var(--text-secondary)", fontSize: 12 }} stroke="var(--border)" />
              <YAxis tick={{ fill: "var(--text-secondary)", fontSize: 12 }} stroke="var(--border)" width={44} />
              <Tooltip
                cursor={{ stroke: "var(--text-muted)" }}
                content={({ active, payload }) =>
                  active && payload?.length ? (
                    <div className="tooltip">
                      t = {Number(payload[0].payload.t).toFixed(2)} s<br />
                      frametime <strong>{Number(payload[0].value).toFixed(2)} ms</strong>
                    </div>
                  ) : null}
              />
              <Line dataKey="ft" stroke="var(--series-1)" strokeWidth={1.5} dot={false} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        )}
      </div>
    </>
  );
}
