import React, { useEffect, useState } from 'react';

/**
 * BatchRunDashboard — D39 (Reza): Automated batch evaluator dashboard.
 * Table of runs showing success_rate and latency_p95; calls the evaluator endpoint.
 */
interface RunRow {
  run_id: string;
  cycles: number;
  picks_ok: number;
  success_rate: number;
  latency_ms_p95: number;
}

export default function BatchRunDashboard({ evalUrl = "/api/batch/evaluate" }: { evalUrl?: string }) {
  const [runs, setRuns] = useState<RunRow[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetch(evalUrl)
      .then((r) => r.json())
      .then((data: RunRow[]) => setRuns(Array.isArray(data) ? data : []))
      .catch(() => setLoading(false))
      .finally(() => setLoading(false));
  }, [evalUrl]);

  if (loading) return <div>Loading runs…</div>;

  return (
    <div style={{ padding: 16, fontFamily: "system-ui, sans-serif" }}>
      <h2>Batch Run Dashboard</h2>
      <table style={{ borderCollapse: "collapse", width: "100%" }}>
        <thead>
          <tr>
            <th style={{ border: "1px solid #999", padding: 8 }}>Run ID</th>
            <th style={{ border: "1px solid #999", padding: 8 }}>Cycles</th>
            <th style={{ border: "1px solid #999", padding: 8 }}>Picks OK</th>
            <th style={{ border: "1px solid #999", padding: 8 }}>Success Rate</th>
            <th style={{ border: "1px solid #999", padding: 8 }}>Latency p95 (ms)</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((r) => (
            <tr key={r.run_id}>
              <td style={{ border: "1px solid #999", padding: 8 }}>{r.run_id}</td>
              <td style={{ border: "1px solid #999", padding: 8 }}>{r.cycles}</td>
              <td style={{ border: "1px solid #999", padding: 8 }}>{r.picks_ok}</td>
              <td style={{ border: "1px solid #999", padding: 8 }}>{(r.success_rate * 100).toFixed(1)}%</td>
              <td style={{ border: "1px solid #999", padding: 8 }}>{r.latency_ms_p95.toFixed(1)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
