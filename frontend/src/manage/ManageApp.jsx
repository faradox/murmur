import { useCallback, useEffect, useState } from "react";
import { api } from "../shared/api.js";
import CalendarView, { currentMonth } from "./CalendarView.jsx";
import DetailView from "./DetailView.jsx";
import NotesView from "./NotesView.jsx";
import SettingsView from "./SettingsView.jsx";
import TagsView from "./TagsView.jsx";
import "./detail.css";

const VIEWS = [
  ["inbox", "Inbox"],
  ["notes", "Notes"],
  ["calendar", "Calendar"],
  ["tags", "Tags"],
  ["trash", "Trash"],
  ["settings", "Settings"],
];

// The view lives in the URL hash (#/notes?tags=todo&day=2026-10-18, #/note/<id>),
// so reload and the back button keep it.
function parseHash() {
  const [path, search = ""] = window.location.hash.replace(/^#\/?/, "").split("?");
  const params = new URLSearchParams(search);
  const [first, noteId] = path.split("/");
  const alias = first === "devices" ? "settings" : first;
  const view = first === "note" && noteId ? "note" : VIEWS.some(([key]) => key === alias) ? alias : "inbox";
  return {
    view,
    noteId,
    filters: { tags: params.getAll("tags"), day: params.get("day") },
    month: params.get("month") || currentMonth(),
  };
}

function toHash(view, params = {}) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (Array.isArray(value)) value.forEach((v) => search.append(key, v));
    else if (value) search.set(key, value);
  }
  const text = search.toString();
  return `#/${view}${text ? `?${text}` : ""}`;
}

export default function ManageApp() {
  const [route, setRoute] = useState(parseHash);
  const [tags, setTags] = useState([]);

  useEffect(() => {
    const onHash = () => setRoute(parseHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const loadTags = useCallback(async () => {
    try {
      setTags((await api.listTags()).tags);
    } catch {
      // The views show their own errors; tags only feed suggestions and filters.
    }
  }, []);

  useEffect(() => {
    loadTags();
  }, [loadTags]);

  const go = (view, params) => {
    window.location.hash = toHash(view, params);
  };

  const { view, filters, month, noteId } = route;
  const openNote = (id) => {
    window.location.hash = `#/note/${id}`;
  };
  let content;
  if (view === "note") {
    content = (
      <DetailView
        key={noteId}
        id={noteId}
        tags={tags}
        onTagsChanged={loadTags}
        onBack={() => (window.history.length > 1 ? window.history.back() : go("notes"))}
      />
    );
  } else if (view === "calendar") {
    content = (
      <CalendarView month={month} onMonth={(m) => go("calendar", { month: m })} onDay={(day) => go("notes", { day })} />
    );
  } else if (view === "tags") {
    content = <TagsView tags={tags} onChanged={loadTags} onOpen={(name) => go("notes", { tags: [name] })} />;
  } else if (view === "settings") {
    content = <SettingsView />;
  } else {
    content = (
      <NotesView
        key={view}
        mode={view}
        filters={filters}
        onFilters={(next) => go("notes", next)}
        tags={tags}
        onTagsChanged={loadTags}
        onOpen={openNote}
      />
    );
  }

  return (
    <div className="manage">
      <header className="topbar">
        <h1>murmur</h1>
        <nav>
          {VIEWS.map(([key, label]) => (
            <button key={key} type="button" className={view === key ? "active" : ""} onClick={() => go(key)}>
              {label}
            </button>
          ))}
          <a className="record-link" href="/capture">
            Record
          </a>
        </nav>
      </header>
      <main>{content}</main>
    </div>
  );
}
