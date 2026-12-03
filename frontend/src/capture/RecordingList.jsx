import { useEffect, useRef, useState } from "react";
import { formatDuration, formatRecordedAt, formatSize } from "../shared/format.js";

// Recordings on this device with their upload state. Audio is deleted locally
// 7 days after upload; the entry stays so the list shows what happened.

const SYNC_BADGES = {
  pending: { label: "waiting", className: "badge" },
  uploaded: { label: "uploaded", className: "badge badge-ok" },
  error: { label: "refused", className: "badge badge-error" },
};

export default function RecordingList({ recordings, activeId, audioSrc, onDelete }) {
  const audioRef = useRef(null);
  const [playingId, setPlayingId] = useState(null);

  useEffect(() => {
    const audio = new Audio();
    audio.addEventListener("ended", () => setPlayingId(null));
    audio.addEventListener("pause", () => setPlayingId(null));
    audioRef.current = audio;
    return () => audio.pause();
  }, []);

  const togglePlay = (recording) => {
    const audio = audioRef.current;
    if (playingId === recording.id) {
      audio.pause();
      return;
    }
    audio.src = audioSrc(recording);
    audio.play().then(
      () => setPlayingId(recording.id),
      () => setPlayingId(null),
    );
  };

  const confirmDelete = (recording) => {
    if (playingId === recording.id) audioRef.current.pause();
    if (window.confirm("Delete this note? If it was uploaded already, it goes to the trash on the server."))
      onDelete(recording.id);
  };

  const finished = recordings.filter((r) => r.id !== activeId);
  if (finished.length === 0) {
    return <p className="empty">No recordings on this phone yet.</p>;
  }

  return (
    <ul className="recordings">
      {finished.map((recording) => (
        <li key={recording.id} className="recording">
          {recording.uri ? (
            <button
              type="button"
              className="play"
              onClick={() => togglePlay(recording)}
              aria-label={playingId === recording.id ? "Pause" : "Play"}
            >
              <span className={playingId === recording.id ? "icon-pause" : "icon-play"} />
            </button>
          ) : (
            <span className="play play-gone" title="Audio only on the server now">
              ✓
            </span>
          )}
          <div className="recording-info">
            <span className="recording-time">{formatRecordedAt(recording.recorded_at)}</span>
            <span className="recording-meta">
              {formatDuration(recording.duration_ms)}
              {recording.size_bytes ? ` · ${formatSize(recording.size_bytes)}` : ""}
              {recording.state === "interrupted" && <span className="badge">interrupted</span>}
              {SYNC_BADGES[recording.sync] && (
                <span
                  className={SYNC_BADGES[recording.sync].className}
                  title={recording.meta_sync_error || recording.audio_sync_error || ""}
                >
                  {SYNC_BADGES[recording.sync].label}
                </span>
              )}
            </span>
            {(recording.description || recording.tags?.length > 0) && (
              <span className="recording-labels">
                {[recording.description, ...(recording.tags || []).map((t) => `#${t}`)].filter(Boolean).join(" ")}
              </span>
            )}
          </div>
          <button type="button" className="delete" onClick={() => confirmDelete(recording)} aria-label="Delete">
            ×
          </button>
        </li>
      ))}
    </ul>
  );
}
