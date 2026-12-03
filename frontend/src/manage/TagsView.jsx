import { useState } from "react";
import { api } from "../shared/api.js";
import { cleanTag } from "../shared/tags.js";

const LANGUAGES = [
  ["", "auto"],
  ["de", "German"],
  ["en", "English"],
  ["ar", "Arabic / Tounsi"],
  ["fr", "French"],
];

function TagRow({ tag, tags, onChanged, onOpen, onError }) {
  const [name, setName] = useState(tag.name);
  const [merging, setMerging] = useState(false);

  const update = async (changes) => {
    try {
      await api.updateTag(tag.id, changes);
      onChanged();
    } catch (e) {
      onError(e.message);
      setName(tag.name);
    }
  };

  const rename = () => {
    const clean = cleanTag(name);
    if (!clean) {
      onError(`"${name}" is not a valid tag name`);
      setName(tag.name);
    } else if (clean !== tag.name) {
      update({ name: clean });
    }
  };

  const merge = async (into) => {
    const target = tags.find((t) => String(t.id) === into);
    setMerging(false);
    if (!target || !window.confirm(`Merge "${tag.name}" into "${target.name}"? "${tag.name}" disappears.`)) return;
    try {
      await api.mergeTag(tag.id, target.id);
      onChanged();
    } catch (e) {
      onError(e.message);
    }
  };

  const remove = async () => {
    const what = tag.count ? ` It is removed from ${tag.count} notes; the notes stay.` : "";
    if (!window.confirm(`Delete the tag "${tag.name}"?${what}`)) return;
    try {
      await api.deleteTag(tag.id);
      onChanged();
    } catch (e) {
      onError(e.message);
    }
  };

  return (
    <tr>
      <td>
        <input
          className="tag-name"
          value={name}
          onChange={(event) => setName(event.target.value)}
          onBlur={rename}
          onKeyDown={(event) => event.key === "Enter" && event.target.blur()}
        />
      </td>
      <td>
        <input
          type="color"
          value={tag.color || "#888888"}
          onChange={(event) => update({ color: event.target.value })}
          title="Color"
        />
        {tag.color && (
          <button type="button" className="link" onClick={() => update({ color: null })}>
            clear
          </button>
        )}
      </td>
      <td>
        <select value={tag.language || ""} onChange={(event) => update({ language: event.target.value || null })}>
          {LANGUAGES.map(([code, label]) => (
            <option key={code} value={code}>
              {label}
            </option>
          ))}
        </select>
      </td>
      <td>
        <label className="check" title="Never sent to a transcription service outside the server">
          <input
            type="checkbox"
            checked={!tag.cloud_allowed}
            onChange={(event) => update({ cloud_allowed: !event.target.checked })}
          />
          local only
        </label>
      </td>
      <td className="count">
        <button type="button" className="link" disabled={!tag.count} onClick={() => onOpen(tag.name)}>
          {tag.count}
        </button>
      </td>
      <td>
        <div className="tag-actions">
          {merging ? (
            <select
              autoFocus
              defaultValue=""
              onChange={(event) => merge(event.target.value)}
              onBlur={() => setMerging(false)}
            >
              <option value="">Merge into…</option>
              {tags
                .filter((t) => t.id !== tag.id)
                .map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                  </option>
                ))}
            </select>
          ) : (
            <button type="button" className="ghost small" onClick={() => setMerging(true)}>
              Merge
            </button>
          )}
          <button type="button" className="ghost small danger" onClick={remove}>
            Delete
          </button>
        </div>
      </td>
    </tr>
  );
}

export default function TagsView({ tags, onChanged, onOpen }) {
  const [error, setError] = useState(null);
  const [newName, setNewName] = useState("");

  const create = async (event) => {
    event.preventDefault();
    const name = cleanTag(newName);
    if (!name) {
      setError(`"${newName}" is not a valid tag name`);
      return;
    }
    try {
      await api.createTag({ name });
      setNewName("");
      setError(null);
      onChanged();
    } catch (e) {
      setError(e.message);
    }
  };

  return (
    <section>
      <div className="section-head">
        <h2>Tags</h2>
        <form className="new-tag" onSubmit={create}>
          <input value={newName} placeholder="New tag" onChange={(event) => setNewName(event.target.value)} />
          <button type="submit" className="primary" disabled={!newName.trim()}>
            Add
          </button>
        </form>
      </div>
      {error && (
        <p className="error" onClick={() => setError(null)}>
          {error}
        </p>
      )}
      <p className="muted">
        Language tells transcription what to expect (M3). "Local only" keeps a note away from any service outside the
        server. When a note has several tags, one "local only" wins.
      </p>
      <table className="tags-table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Color</th>
            <th>Language</th>
            <th>Privacy</th>
            <th>Notes</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {tags.map((tag) => (
            <TagRow
              key={`${tag.id}-${tag.name}`}
              tag={tag}
              tags={tags}
              onChanged={onChanged}
              onOpen={onOpen}
              onError={setError}
            />
          ))}
        </tbody>
      </table>
      {tags.length === 0 && <p className="empty">No tags yet.</p>}
    </section>
  );
}
