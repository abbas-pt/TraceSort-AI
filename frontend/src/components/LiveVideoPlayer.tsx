import React, { useEffect, useRef, useState, useCallback } from 'react';

/**
 * LiveVideoPlayer — D36 (Reza): Live video WebRTC/WS player.
 * Opens a WebSocket, draws frames to a canvas, exposes play/pause/reconnect.
 */
interface LiveVideoPlayerProps {
  wsUrl?: string;
}

export default function LiveVideoPlayer({ wsUrl = "ws://localhost:8080/video" }: LiveVideoPlayerProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const [playing, setPlaying] = useState(false);
  const [connected, setConnected] = useState(false);

  const connect = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) return;
    const ws = new WebSocket(wsUrl);
    wsRef.current = ws;
    ws.onopen = () => setConnected(true);
    ws.onclose = () => {
      setConnected(false);
      setTimeout(reconnect, 1000);
    };
    ws.onmessage = (event) => {
      const video = videoRef.current;
      if (!video) return;
      const blob = new Blob([event.data], { type: "video/mp4" });
      video.src = URL.createObjectURL(blob);
    };
  }, [wsUrl]);

  const reconnect = useCallback(() => {
    if (!playing) return;
    wsRef.current?.close();
    connect();
  }, [playing, connect]);

  const play = useCallback(() => {
    setPlaying(true);
    const video = videoRef.current;
    if (video) video.play();
    if (!connected) connect();
  }, [connected, connect]);

  const pause = useCallback(() => {
    setPlaying(false);
    const video = videoRef.current;
    if (video) video.pause();
  }, []);

  useEffect(() => {
    return () => {
      wsRef.current?.close();
    };
  }, []);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8, padding: 16 }}>
      <div style={{ border: "1px solid #ccc", width: "100%", maxWidth: 640, height: 360 }}>
        <video
          ref={videoRef}
          autoPlay
          playsInline
          style={{ width: "100%", height: "100%", background: "#000" }}
        />
      </div>
      <div style={{ display: "flex", gap: 8 }}>
        <button onClick={play} disabled={playing || !connected}>
          Play
        </button>
        <button onClick={pause} disabled={!playing}>Pause</button>
        <button onClick={reconnect}>Reconnect</button>
      </div>
      <div>
        Connected: {connected ? "yes" : "no"} | Playing: {playing ? "yes" : "no"}
      </div>
    </div>
  );
}
