import React from 'react';

/**
 * TrajectoryViewer — D19 (Reza): Trajectory visualization component.
 * Renders a simple trajectory path overlay for pick-and-place tracking.
 */
interface TrajectoryPoint {
  x: number;
  y: number;
  t: number;
}

interface TrajectoryViewerProps {
  points: TrajectoryPoint[];
}

export default function TrajectoryViewer({
  points,
}: TrajectoryViewerProps): React.ReactElement {
  return (
    <div style={{ padding: 16, fontFamily: 'system-ui, sans-serif', background: '#f5f5f5' }}>
      <h2>Trajectory Viewer</h2>
      <div style={{ marginTop: 8, fontSize: 14, color: '#333' }}>
        Tracked points: {points.length}
      </div>
      <svg
        width={400}
        height={200}
        style={{ border: '1px solid #ccc', marginTop: 8, background: '#fff' }}
      >
        {points.map((p, i) => (
          <circle
            key={i}
            cx={p.x * 40 + 50}
            cy={200 - p.y * 40}
            r={4}
            fill="#2563eb"
          />
        ))}
        {points.length > 1 && (
          <polyline
            points={points.map((p) => `${p.x * 40 + 50},${200 - p.y * 40}`).join(' ')}
            fill="none"
            stroke="#2563eb"
            strokeWidth="2"
          />
        )}
      </svg>
    </div>
  );
}
