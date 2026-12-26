import React, { useState, useEffect } from 'react';

type EmergencyState = 'RUNNING' | 'STOPPED';

interface EmergencyStopProps {
  apiBaseUrl?: string;
  wsUrl?: string;
  onStateChange?: (state: EmergencyState) => void;
}

const EmergencyStop: React.FC<EmergencyStopProps> = ({
  apiBaseUrl = 'http://localhost:8000',
  wsUrl = 'ws://localhost:8000/ws/emergency',
  onStateChange
}) => {
  const [state, setState] = useState<EmergencyState>('RUNNING');
  const [showConfirmModal, setShowConfirmModal] = useState(false);
  const [showResetModal, setShowResetModal] = useState(false);
  const [isPulsing, setIsPulsing] = useState(false);
  const [isLoading, setIsLoading] = useState(false);

  // WebSocket-Listener für Echtzeit-Statusaktualisierungen
  useEffect(() => {
    const ws = new WebSocket(wsUrl);
    
    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        if (data.state) {
          setState(data.state);
          setIsPulsing(data.state === 'STOPPED');
          onStateChange?.(data.state);
        }
      } catch (error) {
        console.error('WebSocket message error:', error);
      }
    };

    ws.onerror = (error) => {
      console.error('WebSocket error:', error);
    };

    return () => {
      ws.close();
    };
  }, [wsUrl, onStateChange]);

  // Initiale Statusabfrage
  useEffect(() => {
    fetchState();
  }, []);

  const fetchState = async () => {
    try {
      const response = await fetch(`${apiBaseUrl}/api/emergency/status`);
      if (response.ok) {
        const data = await response.json();
        setState(data.state);
        setIsPulsing(data.state === 'STOPPED');
        onStateChange?.(data.state);
      }
    } catch (error) {
      console.error('Failed to fetch emergency state:', error);
    }
  };

  const handleStopClick = () => {
    setShowConfirmModal(true);
  };

  const handleConfirmStop = async () => {
    setIsLoading(true);
    setShowConfirmModal(false);
    
    try {
      const response = await fetch(`${apiBaseUrl}/api/emergency/stop`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
      });
      
      if (response.ok) {
        setState('STOPPED');
        setIsPulsing(true);
        onStateChange?.('STOPPED');
      }
    } catch (error) {
      console.error('Failed to trigger emergency stop:', error);
    } finally {
      setIsLoading(false);
    }
  };

  const handleCancelStop = () => {
    setShowConfirmModal(false);
  };

  const handleResetClick = () => {
    setShowResetModal(true);
  };

  const handleConfirmReset = async () => {
    setIsLoading(true);
    setShowResetModal(false);
    
    try {
      const response = await fetch(`${apiBaseUrl}/api/emergency/reset`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
      });
      
      if (response.ok) {
        setState('RUNNING');
        setIsPulsing(false);
        onStateChange?.('RUNNING');
      }
    } catch (error) {
      console.error('Failed to reset emergency state:', error);
    } finally {
      setIsLoading(false);
    }
  };

  const handleCancelReset = () => {
    setShowResetModal(false);
  };

  return (
    <div className="emergency-stop-container">
      <style>{`
        .emergency-stop-container {
          display: flex;
          flex-direction: column;
          align-items: center;
          gap: 20px;
          padding: 20px;
        }

        .emergency-button {
          width: 150px;
          height: 150px;
          border-radius: 50%;
          border: 8px solid #8B0000;
          background: radial-gradient(circle at 30% 30%, #ff6b6b, #dc143c 50%, #8B0000);
          color: white;
          font-size: 28px;
          font-weight: bold;
          cursor: pointer;
          box-shadow: 0 8px 20px rgba(220, 20, 60, 0.5), 
                      inset 0 -4px 8px rgba(0, 0, 0, 0.3),
                      inset 0 4px 8px rgba(255, 255, 255, 0.2);
          transition: all 0.2s ease;
          position: relative;
          text-shadow: 2px 2px 4px rgba(0, 0, 0, 0.5);
        }

        .emergency-button:hover:not(:disabled) {
          transform: scale(1.05);
          box-shadow: 0 12px 28px rgba(220, 20, 60, 0.7),
                      inset 0 -4px 8px rgba(0, 0, 0, 0.3),
                      inset 0 4px 8px rgba(255, 255, 255, 0.2);
        }

        .emergency-button:active:not(:disabled) {
          transform: scale(0.95);
          box-shadow: 0 4px 12px rgba(220, 20, 60, 0.5),
                      inset 0 -2px 4px rgba(0, 0, 0, 0.3),
                      inset 0 2px 4px rgba(255, 255, 255, 0.2);
        }

        .emergency-button:disabled {
          opacity: 0.6;
          cursor: not-allowed;
        }

        .emergency-button.pulsing {
          animation: pulse 1.5s ease-in-out infinite;
        }

        @keyframes pulse {
          0%, 100% {
            box-shadow: 0 8px 20px rgba(220, 20, 60, 0.5),
                        inset 0 -4px 8px rgba(0, 0, 0, 0.3),
                        inset 0 4px 8px rgba(255, 255, 255, 0.2),
                        0 0 0 0 rgba(220, 20, 60, 0.7);
          }
          50% {
            box-shadow: 0 8px 20px rgba(220, 20, 60, 0.5),
                        inset 0 -4px 8px rgba(0, 0, 0, 0.3),
                        inset 0 4px 8px rgba(255, 255, 255, 0.2),
                        0 0 0 20px rgba(220, 20, 60, 0);
          }
        }

        .status-display {
          display: flex;
          align-items: center;
          gap: 10px;
          padding: 10px 20px;
          border-radius: 8px;
          font-weight: 600;
          font-size: 16px;
        }

        .status-display.running {
          background-color: #d4edda;
          color: #155724;
          border: 2px solid #c3e6cb;
        }

        .status-display.stopped {
          background-color: #f8d7da;
          color: #721c24;
          border: 2px solid #f5c6cb;
        }

        .status-indicator {
          width: 12px;
          height: 12px;
          border-radius: 50%;
          animation: blink 1s ease-in-out infinite;
        }

        .status-indicator.running {
          background-color: #28a745;
        }

        .status-indicator.stopped {
          background-color: #dc3545;
        }

        @keyframes blink {
          0%, 100% { opacity: 1; }
          50% { opacity: 0.5; }
        }

        .reset-button {
          padding: 12px 24px;
          background-color: #007bff;
          color: white;
          border: none;
          border-radius: 6px;
          font-size: 16px;
          font-weight: 600;
          cursor: pointer;
          transition: all 0.2s ease;
        }

        .reset-button:hover:not(:disabled) {
          background-color: #0056b3;
          transform: translateY(-2px);
          box-shadow: 0 4px 12px rgba(0, 123, 255, 0.4);
        }

        .reset-button:active:not(:disabled) {
          transform: translateY(0);
        }

        .reset-button:disabled {
          background-color: #6c757d;
          cursor: not-allowed;
          opacity: 0.6;
        }

        .modal-overlay {
          position: fixed;
          top: 0;
          left: 0;
          right: 0;
          bottom: 0;
          background-color: rgba(0, 0, 0, 0.6);
          display: flex;
          align-items: center;
          justify-content: center;
          z-index: 1000;
        }

        .modal-content {
          background-color: white;
          padding: 30px;
          border-radius: 12px;
          max-width: 400px;
          width: 90%;
          box-shadow: 0 10px 40px rgba(0, 0, 0, 0.3);
        }

        .modal-title {
          margin: 0 0 15px 0;
          font-size: 24px;
          font-weight: bold;
          color: #333;
        }

        .modal-message {
          margin: 0 0 25px 0;
          font-size: 16px;
          color: #666;
          line-height: 1.5;
        }

        .modal-buttons {
          display: flex;
          gap: 12px;
          justify-content: flex-end;
        }

        .modal-button {
          padding: 10px 20px;
          border: none;
          border-radius: 6px;
          font-size: 14px;
          font-weight: 600;
          cursor: pointer;
          transition: all 0.2s ease;
        }

        .modal-button.confirm {
          background-color: #dc3545;
          color: white;
        }

        .modal-button.confirm:hover {
          background-color: #c82333;
        }

        .modal-button.confirm-reset {
          background-color: #007bff;
          color: white;
        }

        .modal-button.confirm-reset:hover {
          background-color: #0056b3;
        }

        .modal-button.cancel {
          background-color: #6c757d;
          color: white;
        }

        .modal-button.cancel:hover {
          background-color: #5a6268;
        }

        .modal-button:disabled {
          opacity: 0.6;
          cursor: not-allowed;
        }
      `}</style>

      {/* Statusanzeige */}
      <div className={`status-display ${state.toLowerCase()}`}>
        <div className={`status-indicator ${state.toLowerCase()}`} />
        <span>System Status: {state}</span>
      </div>

      {/* Notstopp-Button */}
      <button
        className={`emergency-button ${isPulsing ? 'pulsing' : ''}`}
        onClick={handleStopClick}
        disabled={isLoading || state === 'STOPPED'}
        aria-label="Notstopp aktivieren"
      >
        E-STOP
      </button>

      {/* Reset-Button (nur anzeigen wenn gestoppt) */}
      {state === 'STOPPED' && (
        <button
          className="reset-button"
          onClick={handleResetClick}
          disabled={isLoading}
          aria-label="System zurücksetzen"
        >
          Reset System
        </button>
      )}

      {/* Bestätigungsmodal für Notstopp */}
      {showConfirmModal && (
        <div className="modal-overlay">
          <div className="modal-content" role="dialog" aria-labelledby="confirm-title">
            <h2 id="confirm-title" className="modal-title">
              Notstopp bestätigen
            </h2>
            <p className="modal-message">
              Möchten Sie wirklich den Notstopp aktivieren? Dies wird alle laufenden Operationen sofort stoppen.
            </p>
            <div className="modal-buttons">
              <button
                className="modal-button cancel"
                onClick={handleCancelStop}
                disabled={isLoading}
                aria-label="Abbrechen"
              >
                Abbrechen
              </button>
              <button
                className="modal-button confirm"
                onClick={handleConfirmStop}
                disabled={isLoading}
                aria-label="Notstopp bestätigen"
              >
                {isLoading ? 'Stoppe...' : 'Bestätigen'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Bestätigungsmodal für Reset */}
      {showResetModal && (
        <div className="modal-overlay">
          <div className="modal-content" role="dialog" aria-labelledby="reset-title">
            <h2 id="reset-title" className="modal-title">
              Reset bestätigen
            </h2>
            <p className="modal-message">
              Möchten Sie das System wirklich zurücksetzen? Stellen Sie sicher, dass alle Systeme sicher sind, bevor Sie fortfahren.
            </p>
            <div className="modal-buttons">
              <button
                className="modal-button cancel"
                onClick={handleCancelReset}
                disabled={isLoading}
                aria-label="Abbrechen"
              >
                Abbrechen
              </button>
              <button
                className="modal-button confirm-reset"
                onClick={handleConfirmReset}
                disabled={isLoading}
                aria-label="Reset bestätigen"
              >
                {isLoading ? 'Setze zurück...' : 'Bestätigen'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default EmergencyStop;