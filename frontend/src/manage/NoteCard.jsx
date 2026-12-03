import { useState } from "react";
import { api } from "../shared/api.js";
import { formatDuration, formatSize } from "../shared/format.js";
import TagInput from "./TagInput.jsx";

export function formatWhen(iso, tz) {
  return new Date(iso).toLocaleString(undefined, {
    weekday: "short",
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    timeZone: tz || undefined,
  });
}

export function TagChip({ name, color, onClick }) {
  const style = color ? { background: `${color}33`, boxShadow: `inset 0 0 0 1px ${color}` } : undefined;
  return onClick ? (
    <button type="button" className="tag" style={style} onClick={onClick}>
      {name}
    </button>
  ) : (
    <span className="tag" style={style}>
      {name}
    </span>
  );
}

// One note. mode "trash" offers restore and delete forever instead of editing.
// onOpen: show an "Open" button (to the detail view). hideAudio: the detail
// view has its own player.
export default function NoteCard({
  capture,
  mode,
  tags,
  onUpdated,
  onRemoved,
  onTagClick,
  onOpen,
  hideAudio = false,
  startEditing = false,
}) {
  const [editing, setEditing] = useState(startEditing);
  const [description, setDescription] = useState(capture.description || "");
  const [tagNames, setTagNames] = useState(capture.tags);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const colors = Object.fromEntries(tags.map((t) => [t.name, t.color]));

  const run = async (action) => {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (e) {
      setError(e.message);
    }
    setBusy(false);
  };

  const save = () =>
    run(async () => {
      const updated = await api.updateCapture(capture.id, { description, tags: tagNames });
      setEditing(false);
      onUpdated(updated);
    });

  const cancel = () => {
    setDescription(capture.description || "");
    setTagNames(capture.tags);
    setEditing(false);
  };

  const onEditorKey = (event) => {
    if (event.key === "Escape") cancel();
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) save();
  };

  return (
    <li className={`note${editing ? " editing" : ""}`}>
      <div className="note-head">
        <span className="note-when">{formatWhen(capture.recorded_at, capture.recorded_tz)}</span>
        <span className="note-meta">
          {formatDuration(capture.duration_ms)}
          {capture.audio ? ` · ${formatSize(capture.audio.size_bytes)}` : ""}
          {capture.transcribing && <span className="badge">transcribing</span>}
        </span>
      </div>

      {editing ? (
        <div className="editor" onKeyDown={onEditorKey}>
          <textarea
            autoFocus
            rows={2}
            value={description}
            placeholder="Description"
            onChange={(event) => setDescription(event.target.value)}
          />
          <TagInput value={tagNames} onChange={setTagNames} suggestions={tags.map((t) => t.name)} />
        </div>
      ) : (
        <>
          {capture.description && <p className="note-description">{capture.description}</p>}
          {capture.tags.length > 0 && (
            <div className="tags">
              {capture.tags.map((name) => (
                <TagChip
                  key={name}
                  name={name}
                  color={colors[name]}
                  onClick={onTagClick && mode !== "trash" ? () => onTagClick(name) : undefined}
                />
              ))}
            </div>
          )}
        </>
      )}

      {!editing && !hideAudio && capture.transcript && (
        <p className="note-transcript" dir="auto">
          {capture.transcript.low_confidence && <span className="badge">rough</span>}
          {capture.transcript.text || <em className="muted">no speech found</em>}
          {capture.transcript.truncated && "…"}
        </p>
      )}

      {hideAudio ? null : capture.audio ? (
        <audio controls preload="none" src={api.audioUrl(capture.id)} />
      ) : (
        <p className="pending">Audio still uploading from the phone</p>
      )}

      {error && <p className="error">{error}</p>}

      <div className="note-actions">
        {mode === "trash" ? (
          <>
            <button
              type="button"
              className="ghost"
              disabled={busy}
              onClick={() => run(async () => onRemoved(await api.restoreCapture(capture.id), "restored"))}
            >
              Restore
            </button>
            <button
              type="button"
              className="ghost danger"
              disabled={busy}
              onClick={() => {
                if (!window.confirm("Delete this note and its audio for good? This cannot be undone.")) return;
                run(async () => onRemoved(await api.purgeCapture(capture.id), "purged"));
              }}
            >
              Delete forever
            </button>
          </>
        ) : editing ? (
          <>
            <button type="button" className="primary" disabled={busy} onClick={save}>
              Save
            </button>
            <button type="button" className="ghost" disabled={busy} onClick={cancel}>
              Cancel
            </button>
          </>
        ) : (
          <>
            {onOpen && (
              <button type="button" className="ghost" onClick={() => onOpen(capture.id)}>
                Open
              </button>
            )}
            <button type="button" className="ghost" onClick={() => setEditing(true)}>
              {mode === "inbox" ? "Label" : "Edit"}
            </button>
            <button
              type="button"
              className="ghost danger"
              disabled={busy}
              onClick={() =>
                run(async () => {
                  await api.trashCapture(capture.id);
                  onRemoved(capture, "trashed");
                })
              }
            >
              Delete
            </button>
          </>
        )}
      </div>
    </li>
  );
}
