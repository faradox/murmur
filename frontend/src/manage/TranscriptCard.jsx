import { useState } from "react";
import { api } from "../shared/api.js";
import { formatDuration } from "../shared/format.js";

function seconds(ms) {
  return ms == null ? "" : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

// One transcript: text (editable), how it was made, timestamps that seek the player.
export default function TranscriptCard({ transcript, languages, onChanged, onSeek }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(transcript.edited_text || transcript.text);
  const [showSegments, setShowSegments] = useState(false);
  const [error, setError] = useState(null);

  const run = async (action) => {
    setError(null);
    try {
      await action();
      onChanged();
    } catch (e) {
      setError(e.message);
    }
  };

  const language = transcript.language || transcript.detected_language;
  const languageLabel = language ? languages[language] || language : "unknown language";
  const how = transcript.language ? "" : " (detected)";

  return (
    <article className={`transcript${transcript.preferred ? " preferred" : ""}`}>
      <header className="transcript-head">
        <span>
          {transcript.preferred && <span className="badge ok">preferred</span>}
          {transcript.low_confidence && (
            <span className="badge" title="Whisper writes Tunisian as Modern Standard Arabic">
              rough
            </span>
          )}
          {transcript.edited_text && <span className="badge">edited</span>}
        </span>
        <span className="muted">
          {transcript.model} · {languageLabel}
          {how} · {seconds(transcript.processing_ms)} ·{" "}
          {new Date(transcript.created_at).toLocaleDateString(undefined, { day: "numeric", month: "short" })}
        </span>
      </header>

      {editing ? (
        <textarea
          className="transcript-editor"
          dir="auto"
          rows={6}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      ) : (
        <p className="transcript-text" dir="auto">
          {transcript.edited_text || transcript.text || <em className="muted">No speech found.</em>}
        </p>
      )}

      {showSegments && !editing && (
        <ol className="segments" dir="auto">
          {transcript.segments.map((segment, index) => (
            <li key={index}>
              <button type="button" className="link" onClick={() => onSeek(segment.start)}>
                {formatDuration(segment.start * 1000)}
              </button>{" "}
              {segment.text}
            </li>
          ))}
        </ol>
      )}

      {error && <p className="error">{error}</p>}

      <div className="note-actions">
        {editing ? (
          <>
            <button
              type="button"
              className="primary"
              onClick={() =>
                run(async () => {
                  await api.updateTranscript(transcript.id, { edited_text: text });
                  setEditing(false);
                })
              }
            >
              Save
            </button>
            <button type="button" className="ghost" onClick={() => setEditing(false)}>
              Cancel
            </button>
            {transcript.edited_text && (
              <button
                type="button"
                className="ghost"
                onClick={() =>
                  run(async () => {
                    await api.updateTranscript(transcript.id, { edited_text: null });
                    setText(transcript.text);
                    setEditing(false);
                  })
                }
              >
                Back to original
              </button>
            )}
          </>
        ) : (
          <>
            <button type="button" className="ghost" onClick={() => setEditing(true)}>
              Edit
            </button>
            {transcript.segments.length > 0 && (
              <button type="button" className="ghost" onClick={() => setShowSegments(!showSegments)}>
                {showSegments ? "Hide timestamps" : "Timestamps"}
              </button>
            )}
            {!transcript.preferred && (
              <button
                type="button"
                className="ghost"
                onClick={() => run(() => api.updateTranscript(transcript.id, { preferred: true }))}
              >
                Make preferred
              </button>
            )}
            <button
              type="button"
              className="ghost danger"
              onClick={() => {
                if (window.confirm("Delete this transcript?")) run(() => api.deleteTranscript(transcript.id));
              }}
            >
              Delete
            </button>
          </>
        )}
      </div>
    </article>
  );
}
