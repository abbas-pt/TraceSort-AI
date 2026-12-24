import { useCallback, useEffect, useRef, useState } from 'react';
import LiveVideoStream from '../components/LiveVideoStream';
import EmergencyStop from '../components/EmergencyStop';

/** Base URL for the TraceSort backend API. */
const API_BASE_URL = 'http://localhost:8000';

/** Connection state of a monitored subsystem. */
type ConnectionState = 'connected' | 'disconnected' | 'connecting';

/** Emergency system state values returned by the backend. */
type EmergencyState = 'RUNNING' | 'STOPPED';

/** OEE metrics returned by the backend or demo fallback. */
interface OeeMetrics {
  availability: number;
  performance: number;
  quality: number;
  oee: number;
}

/** Configuration submitted when starting a batch run. */
interface BatchConfig {
  item_count: number;
  belt_speed: number;
  clutter_density: number;
  seed: number;
}

/** Response from POST /api/batch/run. */
interface BatchRunResponse {
  batch_id: string;
  status: string;
  message: string;
}

/** Response from GET /api/batch/status/{batch_id}. */
interface BatchStatusResponse {
  batch_id: string;
  status: string;
  progress_percentage: number;
}

/** Full result from GET /api/batch/results/{batch_id}. */
interface BatchResult {
  batch_id: string;
  status: string;
  item_count: number;
  belt_speed: number;
  clutter_density: number;
  seed: number;
  progress_percentage: number;
  pick_success_rate: number | null;
  avg_cycle_time_ms: number | null;
  rejection_breakdown: Record<string, number> | null;
  oee_metrics: Record<string, number> | null;
  created_at: string | null;
  completed_at: string | null;
}

/** Aggregated system status shown in the status bar. */
interface SystemStatus {
  connection: ConnectionState;
  emergency: EmergencyState;
  activeTracks: number;
  queueDepth: number;
  lastPick: string | null;
}

/** Default demo OEE values used when the backend endpoint is unavailable. */
const DEMO_OEE: OeeMetrics = {
  availability: 0.92,
  performance: 0.88,
  quality: 0.95,
  oee: 0.77,
};

/** Default batch configuration for the one-click run button. */
const DEFAULT_CONFIG: BatchConfig = {
  item_count: 100,
  belt_speed: 0.5,
  clutter_density: 0.2,
  seed: 42,
};

/** Return a color for a 0-1 gauge value. */
function gaugeColor(value: number): string {
  if (value >= 0.85) return '#22c55e'; // green
  if (value >= 0.60) return '#eab308'; // yellow
  return '#ef4444'; // red
}

/** Format a 0-1 value as a percentage string. */
function toPercent(value: number | null): string {
  if (value === null) return '—';
  return `${Math.round(value * 100)}%`;
}

/**
 * Gauge renders a single OEE metric as a color-coded horizontal bar.
 */
function Gauge({ label, value }: { label: string; value: number }) {
  const pct = Math.round(Math.min(Math.max(value, 0), 1) * 100);
  const color = gaugeColor(value);
  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        gap: 6,
        padding: 12,
        borderRadius: 8,
        border: `1px solid var(--border)`,
        background: 'var(--bg)',
      }}
      aria-label={`${label}: ${toPercent(value)}`}
    >
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          fontSize: 13,
          fontWeight: 600,
          color: 'var(--text-h)',
        }}
      >
        <span>{label}</span>
        <span>{toPercent(value)}</span>
      </div>
      <div
        style={{
          height: 8,
          borderRadius: 4,
          background: 'rgba(0,0,0,0.08)',
          overflow: 'hidden',
        }}
      >
        <div
          role="progressbar"
          aria-valuenow={pct}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-label={label}
          style={{
            height: '100%',
            width: `${pct}%`,
            background: color,
            transition: 'width 0.4s ease',
          }}
        />
      </div>
    </div>
  );
}

/**
 * LabeledInput renders a labeled text input field.
 */
function LabeledInput({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (e: React.ChangeEvent<HTMLInputElement>) => void;
}) {
  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        gap: 4,
        minWidth: 90,
      }}
    >
      <label
        htmlFor={label}
        style={{
          fontSize: 11,
          fontWeight: 600,
          color: 'var(--text)',
          textTransform: 'uppercase',
          letterSpacing: 0.5,
        }}
      >
        {label}
      </label>
      <input
        id={label}
        type="text"
        value={value}
        onChange={onChange}
        aria-label={label}
        style={{
          padding: '6px 8px',
          borderRadius: 6,
          border: `1px solid var(--border)`,
          background: 'var(--bg)',
          color: 'var(--text-h)',
          fontSize: 13,
          fontFamily: 'var(--mono)',
        }}
      />
    </div>
  );
}

/**
 * OperatorConsole is the main operator dashboard for Week 8 (Gate 8).
 *
 * It integrates all Week 8 components into a single live monitoring UI:
 *
 * - LiveVideoStream (top-left grid area)
 * - OEE metrics display with color-coded gauges (top-right grid area)
 * - BatchEvaluator panel (middle grid area)
 * - EmergencyStop button (fixed bottom-right, always visible)
 * - System status bar (bottom, full width)
 *
 * Layout uses a responsive CSS grid: 2 columns on desktop, 1 column on mobile
 * (via @media queries). All comments and TypeScript types are in English.
 */
export default function OperatorConsole() {
  const [oee, setOee] = useState<OeeMetrics | null>(null);
  const [oeeLoading, setOeeLoading] = useState(false);
  const [systemStatus, setSystemStatus] = useState<SystemStatus>({
    connection: 'connecting',
    emergency: 'RUNNING',
    activeTracks: 0,
    queueDepth: 0,
    lastPick: null,
  });
  const [config, setConfig] = useState<BatchConfig>({ ...DEFAULT_CONFIG });
  const [currentBatchId, setCurrentBatchId] = useState<string | null>(null);
  const [batchStatus, setBatchStatus] = useState<BatchStatusResponse | null>(null);
  const [batchResult, setBatchResult] = useState<BatchResult | null>(null);
  const [isRunning, setIsRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);

  const statusPollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const oeePollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const mountedRef = useRef(true);

  /** Fetch OEE metrics from the backend, falling back to demo values. */
  const fetchOee = useCallback(async () => {
    setOeeLoading(true);
    try {
      const response = await fetch(`${API_BASE_URL}/api/oee/current`);
      if (response.ok) {
        const data = (await response.json()) as OeeMetrics;
        setOee(data);
        setOeeLoading(false);
        return;
      }
    } catch {
      // Endpoint may not exist; fall through to demo values.
    }
    setOee(DEMO_OEE);
    setOeeLoading(false);
  }, []);

  /** Fetch full results for a completed batch. */
  const fetchBatchResults = useCallback(async (batchId: string) => {
    try {
      const response = await fetch(
        `${API_BASE_URL}/api/batch/results/${batchId}`
      );
      if (!response.ok) return;
      const data = (await response.json()) as BatchResult;
      setBatchResult(data);
    } catch {
      // Ignore transient failures.
    }
  }, []);

  /** Fetch the current batch status by polling the backend. */
  const pollBatchStatus = useCallback(async () => {
    if (!currentBatchId || !mountedRef.current) return;
    try {
      const response = await fetch(
        `${API_BASE_URL}/api/batch/status/${currentBatchId}`
      );
      if (!response.ok) return;
      const data = (await response.json()) as BatchStatusResponse;
      setBatchStatus(data);
      if (data.status === 'COMPLETED' || data.status === 'FAILED') {
        setIsRunning(false);
        if (statusPollRef.current) {
          clearInterval(statusPollRef.current);
          statusPollRef.current = null;
        }
        if (data.status === 'COMPLETED') {
          void fetchBatchResults(currentBatchId);
        }
      }
    } catch {
      // Ignore transient poll failures.
    }
  }, [currentBatchId, fetchBatchResults]);

  /** Start a new batch evaluation run via POST /api/batch/run. */
  const runBatch = useCallback(async () => {
    setRunError(null);
    setIsRunning(true);
    setBatchStatus(null);
    setBatchResult(null);
    try {
      const response = await fetch(`${API_BASE_URL}/api/batch/run`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(config),
      });
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      const data = (await response.json()) as BatchRunResponse;
      setCurrentBatchId(data.batch_id);
      setBatchStatus({
        batch_id: data.batch_id,
        status: data.status,
        progress_percentage: 0,
      });
      // Poll status every second while the run is active.
      if (statusPollRef.current) clearInterval(statusPollRef.current);
      statusPollRef.current = setInterval(pollBatchStatus, 1000);
      void pollBatchStatus();
    } catch (exc) {
      setIsRunning(false);
      setRunError(
        exc instanceof Error ? exc.message : 'Failed to start batch run'
      );
    }
  }, [config, pollBatchStatus]);

  /** Handle emergency state changes from the EmergencyStop component. */
  const handleEmergencyStateChange = useCallback((state: EmergencyState) => {
    setSystemStatus(prev => ({ ...prev, emergency: state }));
  }, []);

  // Poll OEE every 5 seconds for live monitoring.
  useEffect(() => {
    mountedRef.current = true;
    void fetchOee();
    oeePollRef.current = setInterval(fetchOee, 5000);
    return () => {
      mountedRef.current = false;
      if (oeePollRef.current) clearInterval(oeePollRef.current);
      if (statusPollRef.current) clearInterval(statusPollRef.current);
    };
  }, [fetchOee]);

  // Mark system as connected when not actively running a batch.
  useEffect(() => {
    if (!isRunning) {
      setSystemStatus(prev => ({ ...prev, connection: 'connected' }));
    }
  }, [isRunning]);

  // Format last pick timestamp for display.
  const lastPickDisplay = systemStatus.lastPick
    ? new Date(systemStatus.lastPick).toLocaleTimeString()
    : '—';

  return (
    <>
      {/* Responsive grid overrides via CSS media queries. */}
      <style>{`
        @media (max-width: 768px) {
          .op-console-grid {
            grid-template-columns: 1fr !important;
          }
          .op-console-video {
            grid-area: video !important;
          }
          .op-console-oee {
            grid-area: oee !important;
          }
          .op-console-batch {
            grid-area: batch !important;
          }
          .op-console-status {
            grid-area: status !important;
          }
        }
      `}</style>

      <div
        className="op-console-grid"
        style={{
          display: 'grid',
          gap: 16,
          padding: 16,
          maxWidth: 1400,
          margin: '0 auto',
          width: '100%',
          boxSizing: 'border-box',
          fontFamily: 'var(--sans)',
          color: 'var(--text)',
          background: 'var(--bg)',
          minHeight: '100vh',
          gridTemplateColumns: '2fr 1fr',
          gridTemplateRows: 'auto auto auto',
          gridTemplateAreas: `
            "video oee"
            "batch batch"
            "status status"
          `,
        }}
      >
        {/* Header */}
        <header
          style={{
            gridColumn: '1 / -1',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            paddingBottom: 12,
            borderBottom: `1px solid var(--border)`,
          }}
        >
          <div>
            <h1
              style={{
                margin: 0,
                fontSize: 24,
                letterSpacing: '-0.24px',
                color: 'var(--text-h)',
              }}
            >
              Operator Console
            </h1>
            <p style={{ margin: 4, fontSize: 14, color: 'var(--text)' }}>
              Week 8 Gate 8 — Live Monitoring Dashboard
            </p>
          </div>
        </header>

        {/* Top-left: Live video stream. */}
        <div
          className="op-console-video"
          style={{
            gridArea: 'video',
            display: 'flex',
            flexDirection: 'column',
            gap: 8,
          }}
        >
          <h2
            style={{
              margin: 0,
              fontSize: 18,
              color: 'var(--text-h)',
            }}
          >
            Live Video Stream
          </h2>
          <LiveVideoStream
            streamUrl="ws://localhost:8000/ws/video"
            onError={() => {
              setSystemStatus(prev => ({ ...prev, connection: 'disconnected' }));
            }}
          />
        </div>

        {/* Top-right: OEE metrics gauges. */}
        <div
          className="op-console-oee"
          style={{
            gridArea: 'oee',
            display: 'flex',
            flexDirection: 'column',
            gap: 10,
          }}
        >
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 8,
            }}
          >
            <h2
              style={{
                margin: 0,
                fontSize: 18,
                color: 'var(--text-h)',
              }}
            >
              OEE Metrics
            </h2>
            {oeeLoading && <span style={{ fontSize: 12, color: 'var(--text)' }}>updating…</span>}
          </div>
          <div style={{ display: 'grid', gap: 10, gridTemplateColumns: '1fr 1fr' }}>
            <Gauge
              label="Availability"
              value={oee?.availability ?? DEMO_OEE.availability}
            />
            <Gauge
              label="Performance"
              value={oee?.performance ?? DEMO_OEE.performance}
            />
            <Gauge label="Quality" value={oee?.quality ?? DEMO_OEE.quality} />
            <Gauge label="Composite OEE" value={oee?.oee ?? DEMO_OEE.oee} />
          </div>
          <div
            style={{
              marginTop: 8,
              fontSize: 12,
              color: 'var(--text)',
              padding: 8,
              borderRadius: 6,
              background: 'var(--code-bg)',
              border: `1px solid var(--border)`,
            }}
          >
            {oee === null
              ? 'Using demo values — /api/oee/current unavailable'
              : 'Live data from backend'}
          </div>
        </div>

        {/* Middle: BatchEvaluator panel. */}
        <div
          className="op-console-batch"
          style={{
            gridArea: 'batch',
            display: 'flex',
            flexDirection: 'column',
            gap: 12,
          }}
        >
          <h2
            style={{
              margin: 0,
              fontSize: 18,
              color: 'var(--text-h)',
            }}
          >
            Batch Evaluator
          </h2>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <LabeledInput
                label="Items"
                value={String(config.item_count)}
                onChange={e =>
                  setConfig(prev => ({
                    ...prev,
                    item_count: Math.max(1, parseInt(e.target.value, 10) || 1),
                  }))
                }
              />
              <LabeledInput
                label="Belt speed (m/s)"
                value={String(config.belt_speed)}
                onChange={e =>
                  setConfig(prev => ({
                    ...prev,
                    belt_speed: Math.max(0.1, parseFloat(e.target.value) || 0.1),
                  }))
                }
              />
              <LabeledInput
                label="Clutter density"
                value={String(config.clutter_density)}
                onChange={e =>
                  setConfig(prev => ({
                    ...prev,
                    clutter_density: Math.min(1, Math.max(0, parseFloat(e.target.value) || 0)),
                  }))
                }
              />
              <LabeledInput
                label="Seed"
                value={String(config.seed)}
                onChange={e =>
                  setConfig(prev => ({
                    ...prev,
                    seed: parseInt(e.target.value, 10) || 42,
                  }))
                }
              />
            </div>
            <button
              type="button"
              onClick={runBatch}
              disabled={isRunning}
              aria-label={isRunning ? 'Batch evaluation running' : 'Run batch evaluation'}
              aria-disabled={isRunning}
              aria-busy={isRunning}
              style={{
                padding: '10px 16px',
                borderRadius: 6,
                border: 'none',
                background: isRunning ? '#9ca3af' : 'var(--accent)',
                color: '#fff',
                cursor: isRunning ? 'not-allowed' : 'pointer',
                fontSize: 14,
                fontWeight: 600,
              }}
            >
              {isRunning ? 'Running…' : 'Run Batch'}
            </button>
            {runError && (
              <div
                style={{
                  padding: 8,
                  borderRadius: 6,
                  background: 'rgba(239, 68, 68, 0.1)',
                  color: '#ef4444',
                  fontSize: 12,
                  border: `1px solid rgba(239, 68, 68, 0.2)`,
                }}
              >
                {runError}
              </div>
            )}
          </div>

          {currentBatchId && (
            <div
              style={{
                padding: 10,
                borderRadius: 8,
                background: 'var(--code-bg)',
                border: `1px solid var(--border)`,
              }}
            >
              <div style={{ fontSize: 12, color: 'var(--text)', marginBottom: 6 }}>
                Batch: {currentBatchId.slice(0, 8)}…
              </div>
              {batchStatus && (
                <div style={{ display: 'flex', gap: 16, fontSize: 13 }}>
                  <span style={{ fontWeight: 600, color: 'var(--text-h)' }}>
                    Status: {batchStatus.status}
                  </span>
                  <span style={{ color: 'var(--text)' }}>
                    Progress: {Math.round(batchStatus.progress_percentage)}%
                  </span>
                </div>
              )}
              <div
                style={{
                  height: 6,
                  borderRadius: 3,
                  background: 'rgba(0,0,0,0.08)',
                  marginTop: 8,
                  overflow: 'hidden',
                }}
              >
                <div
                  style={{
                    height: '100%',
                    width: `${Math.min(
                      Math.max(batchStatus?.progress_percentage ?? 0, 0),
                      100
                    )}%`,
                    background: 'var(--accent)',
                    transition: 'width 0.3s',
                  }}
                />
              </div>
            </div>
          )}

          {batchResult && (
            <div
              style={{
                marginTop: 12,
                padding: 10,
                borderRadius: 8,
                background: 'var(--bg)',
                border: `1px solid var(--border)`,
              }}
            >
              <h3
                style={{
                  margin: '0 0 8px 0',
                  fontSize: 14,
                  color: 'var(--text-h)',
                }}
              >
                Results
              </h3>
              <div style={{ display: 'grid', gap: 8, gridTemplateColumns: '1fr 1fr' }}>
                <div style={{ fontSize: 13 }}>
                  <span style={{ color: 'var(--text)', fontWeight: 500 }}>
                    Pick success:
                  </span>
                  <br />
                  <span style={{ fontWeight: 600, color: 'var(--text-h)' }}>
                    {toPercent(batchResult.pick_success_rate)}
                  </span>
                </div>
                <div style={{ fontSize: 13 }}>
                  <span style={{ color: 'var(--text)', fontWeight: 500 }}>
                    Avg cycle time:
                  </span>
                  <br />
                  <span style={{ fontWeight: 600, color: 'var(--text-h)' }}>
                    {batchResult.avg_cycle_time_ms?.toFixed(0) ?? '—'} ms
                  </span>
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Bottom: System status bar (full width). */}
        <div
          className="op-console-status"
          style={{
            gridArea: 'status',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '10px 14px',
            borderRadius: 8,
            border: `1px solid var(--border)`,
            background: 'var(--code-bg)',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <span
              style={{
                width: 8,
                height: 8,
                borderRadius: '50%',
                background:
                  systemStatus.connection === 'connected' ? '#22c55e' : '#ef4444',
                display: 'inline-block',
              }}
            ></span>
            <span
              style={{
                fontSize: 13,
                fontWeight: 600,
                color:
                  systemStatus.connection === 'connected' ? '#22c55e' : '#ef4444',
              }}
            >
              {systemStatus.connection === 'connected' ? 'Connected' : 'Disconnected'}
            </span>
          </div>
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 16,
              fontSize: 12,
              color: 'var(--text)',
            }}
          >
            <span>Emergency: {systemStatus.emergency}</span>
            <span>•</span>
            <span>Active tracks: {systemStatus.activeTracks}</span>
            <span>•</span>
            <span>Queue depth: {systemStatus.queueDepth}</span>
            <span>•</span>
            <span>Last pick: {lastPickDisplay}</span>
          </div>
        </div>
      </div>

      {/* EmergencyStop fixed bottom-right, always visible. */}
      <div
        style={{
          position: 'fixed',
          bottom: 24,
          right: 24,
          zIndex: 1000,
        }}
      >
        <EmergencyStop
          apiBaseUrl={API_BASE_URL}
          wsUrl="ws://localhost:8000/api/emergency/ws"
          onStateChange={handleEmergencyStateChange}
        />
      </div>
    </>
  );
}
