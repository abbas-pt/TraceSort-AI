import React, { useEffect, useState } from 'react';

/**
 * RelabelPanel — D36-D40 (Reza, Supplemental K.4): Operator relabeling UI.
 * Lists candidates from data/active_learning/candidates, with accept/reject/relabel
 * buttons that POST the result back to the backend.
 */
interface Candidate {
  frame_id: string;
  score: number;
  meta?: Record<string, unknown>;
}

interface RelabelPanelProps {
  candidatesUrl?: string;
  relabelUrl?: string;
}

export default function RelabelPanel({ candidatesUrl = "/api/candidates", relabelUrl = "/api/relabel" }: RelabelPanelProps) {
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [loading, setLoading] = useState(true);
  const [status, setStatus] = useState<string | null>(null);

  useEffect(() => {
    fetch(candidatesUrl)
      .then((r) => r.json())
      .then((data: Candidate[]) => {
        setCandidates(Array.isArray(data) ? data : []);
        setLoading(false);
      })
      .catch(() => setLoading(false));
  }, [candidatesUrl]);

  const handleAction = (frameId: string, action: "accept" | "reject" | "relabel") => {
    fetch(relabelUrl, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ frame_id: frameId, action }),
    })
      .then((r) => r.json())
      .then(() => {
        setStatus(`${action}: ${frameId}`);
        setCandidates(candidates.filter((c) => c.frame_id !== frameId));
      })
      .catch(() => setStatus("error"));
  };

  if (loading) return <div>Loading candidates…</div>;

  return (
    <div style={{ padding: 16, fontFamily: "system-ui, sans-serif" }}>
      <h2>Relabel Panel</h2>
      {status && <div style={{ marginBottom: 8 }}>{status}</div>}
      <table style={{ borderCollapse: "collapse", width: "100%" }}>
        <thead>
          <tr>
            <th style={{ border: "1px solid #999", padding: 8 }}>Frame ID</th>
            <th style={{ border: "1px solid #999", padding: 8 }}>Score</th>
            <th style={{ border: "1px solid #999", padding: 8 }}>Action</th>
          </tr>
        </thead>
        <tbody>
          {candidates.map((c) => (
            <tr key={c.frame_id}>
              <td style={{ border: "1px solid #999", padding: 8 }}>{c.frame_id}</td>
              <td style={{ border: "1px solid #999", padding: 8 }}>{c.score?.toFixed(3) ?? "-"}</td>
              <td style={{ border: "1px solid #999", padding: 8 }}>
                <button onClick={() => handleAction(c.frame_id, "accept")}>Accept</button>{" "}
                <button onClick={() => handleAction(c.frame_id, "reject")}>Reject</button>{" "}
                <button onClick={() => handleAction(c.frame_id, "relabel")}>Relabel</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
