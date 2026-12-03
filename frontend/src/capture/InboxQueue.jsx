import { formatDuration, formatRecordedAt } from "../shared/format.js";

// Spec 3.4: Inbox holds notes not labeled on this phone yet; Queue everything
// the server has not confirmed yet.

export function InboxView({ recordings, onOpen, onDismiss }) {
  if (recordings.length === 0) {
    return <p className="empty">Nothing to label. Notes stopped from the tile or the notification land here.</p>;
  }
  return (
    <ul className="recordings">
      {recordings.map((recording) => (
        <li key={recording.id} className="recording">
          <button type="button" className="recording-info as-button" onClick={() => onOpen(recording.id)}>
            <span className="recording-time">{formatRecordedAt(recording.recorded_at)}</span>
            <span className="recording-meta">{formatDuration(recording.duration_ms)} · tap to label</span>
          </button>
          <button
            type="button"
            className="dismiss"
            onClick={() => onDismiss(recording.id)}
            title="Remove from the inbox without labels (for example when labeled on the laptop)"
          >
            Done
          </button>
        </li>
      ))}
    </ul>
  );
}

function queueState(recording, sync, pairing) {
  if (recording.sync === "error") {
    return { text: `refused: ${recording.meta_sync_error || recording.audio_sync_error}`, tone: "warn" };
  }
  if (!pairing.paired || pairing.authFailed) return { text: "waiting for pairing", tone: "muted" };
  if (sync.running) return { text: "uploading", tone: "muted" };
  return { text: sync.lastError ? `waiting: ${sync.lastError}` : "waiting for network", tone: "muted" };
}

export function QueueView({ recordings, sync, pairing, onUploadNow }) {
  return (
    <>
      <div className="queue-head">
        <span className="muted">
          {pairing.paired
            ? pairing.authFailed
              ? "Pairing expired: pair again under Device."
              : `${recordings.length} not confirmed by the server`
            : "Not paired: notes stay on this phone."}
        </span>
        <button type="button" className="secondary" disabled={!pairing.paired || sync.running} onClick={onUploadNow}>
          {sync.running ? "Uploading..." : "Upload now"}
        </button>
      </div>
      {recordings.length === 0 ? (
        <p className="empty">Everything is on the server.</p>
      ) : (
        <ul className="recordings">
          {recordings.map((recording) => {
            const state = queueState(recording, sync, pairing);
            return (
              <li key={recording.id} className="recording">
                <div className="recording-info">
                  <span className="recording-time">{formatRecordedAt(recording.recorded_at)}</span>
                  <span className="recording-meta">
                    {formatDuration(recording.duration_ms)}
                    {recording.description ? ` · ${recording.description}` : ""}
                  </span>
                  <span className={`queue-state tone-${state.tone}`}>{state.text}</span>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}
