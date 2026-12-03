import { useCallback, useEffect, useState } from "react";
import { api } from "../shared/api.js";
import NoteCard from "./NoteCard.jsx";

const TITLES = { inbox: "Inbox", notes: "Notes", trash: "Trash" };
const EMPTY = {
  inbox: "Nothing to label. Notes without description and tags land here.",
  notes: "No notes match.",
  trash: "The trash is empty. Deleted notes stay here 30 days.",
};

function formatDay(day) {
  return new Date(`${day}T12:00:00`).toLocaleDateString(undefined, {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  });
}

function useDebounced(value, ms) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return debounced;
}

// mode: "inbox" | "notes" | "trash". filters: { day, tags } from the URL.
export default function NotesView({ mode, filters, onFilters, tags, onTagsChanged, onOpen }) {
  const [captures, setCaptures] = useState([]);
  const [next, setNext] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [undo, setUndo] = useState(null);
  const [search, setSearch] = useState("");
  const [tagMode, setTagMode] = useState("and");
  const q = useDebounced(search, 300);
  const filterTags = filters.tags || [];
  const day = filters.day || null;

  const load = useCallback(
    async (before) => {
      setLoading(true);
      setError(null);
      try {
        const params =
          mode === "inbox"
            ? { inbox: true, before }
            : mode === "trash"
              ? { trash: true, before }
              : { before, q, tags: filterTags, tagMode, day };
        const page = await api.listCaptures(params);
        setCaptures((current) => (before ? [...current, ...page.captures] : page.captures));
        setNext(page.next);
      } catch (e) {
        setError(e.message);
      }
      setLoading(false);
    },
    // filterTags is a fresh array per render; its contents are the dependency.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [mode, q, filterTags.join(","), tagMode, day],
  );

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => setUndo(null), [mode]);

  const replace = (updated) => {
    // A labeled note leaves the inbox.
    if (mode === "inbox" && (updated.description || updated.tags.length)) {
      setCaptures((current) => current.filter((c) => c.id !== updated.id));
    } else {
      setCaptures((current) => current.map((c) => (c.id === updated.id ? updated : c)));
    }
    onTagsChanged();
  };

  const remove = (capture, action) => {
    setCaptures((current) => current.filter((c) => c.id !== capture.id));
    setUndo(action === "trashed" ? capture : null);
    onTagsChanged();
  };

  const undoTrash = async () => {
    const capture = undo;
    setUndo(null);
    try {
      await api.restoreCapture(capture.id);
      load();
    } catch (e) {
      setError(e.message);
    }
  };

  const addFilterTag = (name) => {
    if (name && !filterTags.includes(name)) onFilters({ ...filters, tags: [...filterTags, name] });
  };

  return (
    <section>
      <div className="section-head">
        <h2>
          {TITLES[mode]}
          {day && <span className="muted"> · {formatDay(day)}</span>}
        </h2>
        <button type="button" className="ghost" onClick={() => load()} disabled={loading}>
          Refresh
        </button>
      </div>

      {mode === "notes" && (
        <div className="filters">
          <input
            type="search"
            className="search"
            placeholder="Search descriptions and transcripts"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
          <select value="" onChange={(event) => addFilterTag(event.target.value)}>
            <option value="">Filter by tag</option>
            {tags
              .filter((t) => !filterTags.includes(t.name))
              .map((t) => (
                <option key={t.id} value={t.name}>
                  {t.name} ({t.count})
                </option>
              ))}
          </select>
          {filterTags.length > 1 && (
            <button type="button" className="ghost small" onClick={() => setTagMode(tagMode === "and" ? "or" : "and")}>
              {tagMode === "and" ? "all of" : "any of"}
            </button>
          )}
          {filterTags.map((name) => (
            <span key={name} className="tag removable">
              {name}
              <button
                type="button"
                aria-label={`Remove filter ${name}`}
                onClick={() => onFilters({ ...filters, tags: filterTags.filter((t) => t !== name) })}
              >
                ×
              </button>
            </span>
          ))}
          {day && (
            <span className="tag removable">
              {day}
              <button type="button" aria-label="Remove day filter" onClick={() => onFilters({ ...filters, day: null })}>
                ×
              </button>
            </span>
          )}
        </div>
      )}

      {undo && (
        <div className="toast">
          Moved to the trash.
          <button type="button" className="ghost small" onClick={undoTrash}>
            Undo
          </button>
        </div>
      )}
      {error && <p className="error">{error}</p>}
      {!loading && captures.length === 0 && !error && <p className="empty">{EMPTY[mode]}</p>}

      <ul className="notes">
        {captures.map((capture) => (
          <NoteCard
            key={capture.id}
            capture={capture}
            mode={mode}
            tags={tags}
            onUpdated={replace}
            onRemoved={remove}
            onTagClick={mode === "notes" ? addFilterTag : undefined}
            onOpen={mode === "trash" ? undefined : onOpen}
          />
        ))}
      </ul>
      {next && (
        <button type="button" className="ghost more" onClick={() => load(next)} disabled={loading}>
          Load more
        </button>
      )}
    </section>
  );
}
