import { useCallback, useEffect, useRef, useState } from 'react';

/** Connection status of the video WebSocket stream. */
type ConnectionStatus = 'connecting' | 'connected' | 'disconnected' | 'reconnecting';

/** Props for the LiveVideoStream component. */
export interface LiveVideoStreamProps {
  /** WebSocket URL for the video stream. Defaults to the local backend endpoint. */
  streamUrl?: string;
  /** Additional CSS class name applied to the root element. */
  className?: string;
  /** Callback fired when a WebSocket error event occurs. */
  onError?: (error: Event) => void;
}

/**
 * LiveVideoStream connects via WebSocket to a backend video endpoint and renders
 * incoming JPEG frames as a live video feed. Handles reconnection with
 * exponential backoff and shows a connection status badge.
 */
export default function LiveVideoStream({
  streamUrl = 'ws://localhost:8000/ws/video',
  className,
  onError,
}: LiveVideoStreamProps) {
  const [status, setStatus] = useState<ConnectionStatus>('connecting');
  const [frameUrl, setFrameUrl] = useState<string | null>(null);
  const [streamError, setStreamError] = useState<Event | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const reconnectAttemptsRef = useRef(0);
  const frameBlobUrlRef = useRef<string | null>(null);
  const mountedRef = useRef(true);

  const backoffDelays = [1000, 2000, 4000];
  const maxBackoffMs = 30000;

  /** Revoke any previously created blob URL to avoid memory leaks. */
  const revokeFrameUrl = useCallback(() => {
    if (frameBlobUrlRef.current) {
      URL.revokeObjectURL(frameBlobUrlRef.current);
      frameBlobUrlRef.current = null;
    }
    setFrameUrl(null);
  }, []);

  /** Establish a WebSocket connection and handle incoming JPEG frames. */
  const connect = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      return;
    }

    setStatus('connecting');
    const socket = new WebSocket(streamUrl);
    wsRef.current = socket;

    socket.binaryType = 'arraybuffer';

    socket.onopen = () => {
      if (!mountedRef.current) return;
      setStatus('connected');
      reconnectAttemptsRef.current = 0;
      setStreamError(null);
    };

    socket.onmessage = event => {
      if (!mountedRef.current) return;
      const data = event.data;
      if (data === null) return;
      try {
        const blob =
          data instanceof Blob
            ? data
            : new Blob([data as ArrayBuffer], { type: 'image/jpeg' });
        const url = URL.createObjectURL(blob);
        revokeFrameUrl();
        frameBlobUrlRef.current = url;
        setFrameUrl(url);
      } catch (err) {
        console.error('Failed to decode video frame:', err);
      }
    };

    socket.onclose = () => {
      if (!mountedRef.current) return;
      revokeFrameUrl();
      wsRef.current = null;
      setStatus('disconnected');

      // Exponential backoff: 1s, 2s, 4s, capped at 30s.
      if (reconnectTimeoutRef.current) {
        clearTimeout(reconnectTimeoutRef.current);
      }
      const delayIndex = Math.min(
        reconnectAttemptsRef.current,
        backoffDelays.length - 1,
      );
      const delay = Math.min(backoffDelays[delayIndex], maxBackoffMs);

      setStatus('reconnecting');
      reconnectAttemptsRef.current += 1;

      reconnectTimeoutRef.current = setTimeout(() => {
        if (!mountedRef.current) return;
        connect();
      }, delay);
    };

    socket.onerror = event => {
      if (!mountedRef.current) return;
      setStreamError(event);
      onError?.(event);
    };
  }, [streamUrl, onError, revokeFrameUrl]);

  useEffect(() => {
    mountedRef.current = true;
    connect();

    return () => {
      mountedRef.current = false;
      if (reconnectTimeoutRef.current) {
        clearTimeout(reconnectTimeoutRef.current);
        reconnectTimeoutRef.current = null;
      }
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
      revokeFrameUrl();
    };
  }, [connect, revokeFrameUrl]);

  useEffect(() => {
    if (!mountedRef.current) return;
    if (wsRef.current) {
      wsRef.current.close();
    }
    wsRef.current = null;
    reconnectAttemptsRef.current = 0;
    connect();
  }, [streamUrl, connect]);

  const statusConfig: Record<
    ConnectionStatus,
    { bg: string; color: string; border: string; label: string }
  > = {
    connected: {
      bg: 'var(--accent-bg)',
      color: 'var(--accent)',
      border: '1px solid var(--accent-border)',
      label: 'Connected',
    },
    disconnected: {
      bg: 'rgba(239, 68, 68, 0.1)',
      color: '#ef4444',
      border: '1px solid rgba(239, 68, 68, 0.5)',
      label: 'Disconnected',
    },
    reconnecting: {
      bg: 'rgba(245, 158, 11, 0.1)',
      color: '#f59e0b',
      border: '1px solid rgba(245, 158, 11, 0.5)',
      label: 'Reconnecting',
    },
    connecting: {
      bg: 'rgba(59, 130, 246, 0.1)',
      color: '#3b82f6',
      border: '1px solid rgba(59, 130, 246, 0.5)',
      label: 'Connecting',
    },
  };

  const current = statusConfig[status];

  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        gap: 12,
        fontFamily: 'var(--sans)',
      }}
      className={className}
    >
      <div
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          gap: 6,
          padding: '4px 10px',
          borderRadius: 9999,
          fontSize: 12,
          fontWeight: 600,
          background: current.bg,
          color: current.color,
          border: current.border,
        }}
      >
        {current.label}
      </div>

      {frameUrl ? (
        <img
          src={frameUrl}
          alt="Live video feed from PyBullet simulation"
          style={{
            maxWidth: '100%',
            maxHeight: 600,
            background: 'var(--bg)',
            border: '1px solid var(--border)',
            borderRadius: 8,
            boxShadow: 'var(--shadow)',
            display: 'block',
          }}
        />
      ) : (
        <div
          style={{
            width: 640,
            height: 360,
            background: 'var(--code-bg)',
            border: '1px solid var(--border)',
            borderRadius: 8,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            gap: 8,
            color: 'var(--text)',
          }}
        >
          <span>Video stream unavailable</span>
          {status === 'disconnected' && <span>Reconnecting automatically…</span>}
        </div>
      )}

      {streamError && (
        <div
          style={{
            padding: '8px 12px',
            borderRadius: 6,
            background: 'rgba(239, 68, 68, 0.1)',
            color: '#ef4444',
            fontSize: 12,
            border: '1px solid rgba(239, 68, 68, 0.2)',
          }}
        >
          Stream error. Reconnecting automatically…
        </div>
      )}
    </div>
  );
}
