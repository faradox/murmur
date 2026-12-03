import { useState } from "react";
import { formatDuration, formatRecordedAt } from "../shared/format.js";
import { cleanTag } from "../shared/tags.js";
import "./labels.css";

// Spec 3.3. Save and Later both leave the note queued for upload; the sheet
// only decides whether labels go with it now. Discard asks once.
export default function LabelSheet({ recording, tagChoices, audioSrc, onSave, onLater, onDiscard }) {
  const [description, setDescription] = useState(recording.description || "");
  const [selected, setSelected] = useState(recording.tags || []);
  const [extra, setExtra] = useState([]);
  const [newTag, setNewTag] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const choices = [...extra, ...tagChoices.filter((t) => !extra.some((e) => e.name === t.name))];
  for (const name of selected) {
    if (!choices.some((t) => t.name === name)) choices.unshift({ name, color: null });
  }

  const toggle = (name) =>
    setSelected((current) => (current.includes(name) ? current.filter((t) => t !== name) : [...current, name]));

  const addTag = (event) => {
    event.preventDefault();
    const name = cleanTag(newTag);
    if (!name) {
      setError(`"${newTag}" is not a valid tag (letters, digits, - _ . :)`);
      return;
    }
    setError(null);
    if (!choices.some((t) => t.name === name)) setExtra((current) => [{ name, color: null }, ...current]);
    if (!selected.includes(name)) setSelected((current) => [...current, name]);
    setNewTag("");
  };

  const run = async (action) => {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  };

  const src = audioSrc(recording);

  return (
    <div className="sheet-backdrop">
      <section className="sheet" role="dialog" aria-label="Label this note">
        <header className="sheet-head">
          <h2>Label this note</h2>
          <span className="muted">
            {formatRecordedAt(recording.recorded_at)} · {formatDuration(recording.duration_ms)}
          </span>
        </header>

        {src && <audio className="sheet-audio" controls preload="metadata" src={src} />}

        <textarea
          className="sheet-description"
          rows={2}
          placeholder="What is it about? (optional)"
          value={description}
          onChange={(event) => setDescription(event.target.value)}
        />

        <div className="chips">
          {choices.map((tag) => {
            const on = selected.includes(tag.name);
            const style = tag.color && on ? { background: tag.color, borderColor: tag.color } : undefined;
            return (
              <button
                key={tag.name}
                type="button"
                className={`chip${on ? " on" : ""}`}
                style={style}
                aria-pressed={on}
                onClick={() => toggle(tag.name)}
              >
                {tag.name}
              </button>
            );
          })}
        </div>

        <form className="new-tag" onSubmit={addTag}>
          <input
            value={newTag}
            placeholder="New tag"
            autoCapitalize="none"
            autoCorrect="off"
            onChange={(event) => setNewTag(event.target.value)}
          />
          <button type="submit" className="secondary" disabled={!newTag.trim()}>
            Add
          </button>
        </form>

        {error && <p className="error">{error}</p>}

        <div className="sheet-actions">
          <button
            type="button"
            className="primary"
            disabled={busy}
            onClick={() => run(() => onSave(description.trim() || null, selected))}
          >
            Save
          </button>
          <button type="button" className="secondary" disabled={busy} onClick={onLater}>
            Later
          </button>
        </div>
        <button
          type="button"
          className="discard"
          disabled={busy}
          onClick={() => {
            if (window.confirm("Discard this note? If it was uploaded already, it goes to the trash on the server.")) {
              run(onDiscard);
            }
          }}
        >
          Discard
        </button>
      </section>
    </div>
  );
}
