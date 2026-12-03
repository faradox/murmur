import { useCallback, useEffect, useRef, useState } from "react";
import { recorder } from "../shared/recorder.js";
import { formatDuration } from "../shared/format.js";
import DevicePanel from "./DevicePanel.jsx";
import { InboxView, QueueView } from "./InboxQueue.jsx";
import LabelSheet from "./LabelSheet.jsx";
import RecordingList from "./RecordingList.jsx";
import { readAutoStart, writeAutoStart } from "./settings.js";

// Coming back to the app after this long counts as "opening it to record".
const RESUME_AUTO_START_MS = 10_000;

// Module level, so React's dev double-mount does not start twice.
let coldStartHandled = false;

function syncSummary(pairing, sync) {
  if (!pairing.paired) return { text: "Not paired: notes stay on this phone", tone: "warn" };
  if (pairing.authFailed) return { text: "Pairing expired: pair again under Device", tone: "warn" };
  if (sync.running) return { text: "Uploading...", tone: "muted" };
  if (sync.pending > 0) {
    const reason = sync.lastError ? ` (${sync.lastError})` : "";
    return { text: `${sync.pending} waiting to upload${reason}`, tone: "muted" };
  }
  if (sync.errors > 0) return { text: `${sync.errors} refused by the server`, tone: "warn" };
  return { text: "All notes uploaded", tone: "ok" };
}

// Chips for the label sheet: tags used on this phone lately first (most used
// first), then the rest of the server's tags.
function tagChoices(recordings, serverTags) {
  const counts = new Map();
  for (const recording of recordings.slice(0, 50)) {
    for (const name of recording.tags || []) counts.set(name, (counts.get(name) || 0) + 1);
  }
  const colors = new Map(serverTags.map((t) => [t.name, t.color]));
  const recent = [...counts.keys()].sort((a, b) => counts.get(b) - counts.get(a));
  const rest = serverTags.map((t) => t.name).filter((name) => !counts.has(name));
  return [...recent, ...rest].map((name) => ({ name, color: colors.get(name) || null }));
}

export default function CaptureApp() {
  const [view, setView] = useState("record");
  const [status, setStatus] = useState({ recording: false, lastEvent: "idle" });
  const [recordings, setRecordings] = useState([]);
  const [pairing, setPairing] = useState({ paired: false });
  const [sync, setSync] = useState({ pending: 0, errors: 0 });
  const [now, setNow] = useState(Date.now());
  const [error, setError] = useState(null);
  const [labelId, setLabelId] = useState(null);
  const [serverTags, setServerTags] = useState([]);
  const autoStartRef = useRef(readAutoStart());
  // Set when the stop button here is pressed: that recording gets the label sheet.
  const sheetForRef = useRef(null);

  const refresh = useCallback(async () => {
    try {
      const [list, pair, syncStatus] = await Promise.all([
        recorder.list(),
        recorder.getPairing(),
        recorder.getSyncStatus(),
      ]);
      setRecordings(list);
      setPairing(pair);
      setSync(syncStatus);
    } catch (e) {
      setError(e.message);
    }
  }, []);

  const start = useCallback(async () => {
    setError(null);
    try {
      await recorder.start();
    } catch (e) {
      setError(e.message);
    }
  }, []);

  const loadTags = useCallback(async () => {
    try {
      setServerTags(await recorder.getTags());
      setServerTags(await recorder.refreshTags());
    } catch {
      // Offline or not paired: the cached list stays.
    }
  }, []);

  const stop = useCallback(async () => {
    sheetForRef.current = status.id || null;
    try {
      await recorder.stop();
    } catch (e) {
      setError(e.message);
    }
  }, [status.id]);

  useEffect(() => {
    const offState = recorder.onStateChange((next) => {
      setStatus(next);
      setError(next.lastError || null);
      if (!next.recording) {
        if (next.lastEvent === "stopped" && next.lastFinishedId && next.lastFinishedId === sheetForRef.current) {
          setLabelId(next.lastFinishedId);
        }
        sheetForRef.current = null;
        refresh();
      }
    });
    const offSync = recorder.onSyncChange((next) => {
      setSync(next);
      if (!next.running) refresh();
    });

    recorder.getStatus().then((current) => {
      setStatus(current);
      if (coldStartHandled) return;
      coldStartHandled = true;
      if (recorder.kind !== "none" && recorder.kind !== "browser" && autoStartRef.current && !current.recording)
        start();
    });
    refresh();
    loadTags();

    let hiddenAt = null;
    const onVisibility = async () => {
      if (document.hidden) {
        hiddenAt = Date.now();
        return;
      }
      const away = hiddenAt == null ? 0 : Date.now() - hiddenAt;
      hiddenAt = null;
      const current = await recorder.getStatus();
      setStatus(current);
      refresh();
      if (recorder.kind === "none" || recorder.kind === "browser") return;
      if (away >= RESUME_AUTO_START_MS && autoStartRef.current && !current.recording) {
        setView("record");
        start();
      }
    };
    document.addEventListener("visibilitychange", onVisibility);

    return () => {
      offState();
      offSync();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [refresh, start, loadTags]);

  useEffect(() => {
    if (!status.recording) return undefined;
    const timer = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(timer);
  }, [status.recording]);

  const remove = async (id) => {
    try {
      await recorder.remove(id);
    } catch (e) {
      setError(e.message);
    }
    refresh();
  };

  const act = async (action) => {
    try {
      await action();
    } catch (e) {
      setError(e.message);
    }
    refresh();
  };

  const saveLabels = async (description, tags) => {
    await recorder.setLabels(labelId, description, tags);
    setLabelId(null);
    refresh();
  };

  const discard = async () => {
    await recorder.remove(labelId);
    setLabelId(null);
    refresh();
  };

  const setAutoStart = (on) => {
    autoStartRef.current = on;
    writeAutoStart(on);
  };

  const recording = status.recording;
  const summary = syncSummary(pairing, sync);
  const finished = recordings.filter((r) => r.id !== status.id && r.state !== "recording");
  const inbox = finished.filter((r) => !r.labeled);
  const queue = finished.filter((r) => r.sync === "pending" || r.sync === "error");
  const labelTarget = labelId && recordings.find((r) => r.id === labelId);
  const tab = (key, label, count) => (
    <button type="button" className={view === key ? "active" : ""} onClick={() => setView(key)}>
      {label}
      {count > 0 && <span className="tab-count">{count}</span>}
    </button>
  );

  return (
    <main className="capture">
      <header className="capture-header">
        <h1>murmur</h1>
        <nav className="tabs">
          {tab("record", "Record")}
          {tab("inbox", "Inbox", inbox.length)}
          {tab("queue", "Queue", queue.length)}
          {recorder.kind === "browser" ? (
            <a className="tab-link" href="/">
              Notes
            </a>
          ) : (
            tab("device", "Device")
          )}
        </nav>
      </header>

      {labelTarget && (
        <LabelSheet
          key={labelTarget.id}
          recording={labelTarget}
          tagChoices={tagChoices(recordings, serverTags)}
          audioSrc={recorder.audioSrc}
          onSave={saveLabels}
          onLater={() => setLabelId(null)}
          onDiscard={discard}
        />
      )}

      {view === "inbox" ? (
        <InboxView
          recordings={inbox}
          onOpen={(id) => {
            loadTags();
            setLabelId(id);
          }}
          onDismiss={(id) => act(() => recorder.markLabeled(id))}
        />
      ) : view === "queue" ? (
        <QueueView recordings={queue} sync={sync} pairing={pairing} onUploadNow={() => act(() => recorder.syncNow())} />
      ) : view === "device" ? (
        <DevicePanel
          pairing={pairing}
          sync={sync}
          onChanged={refresh}
          autoStart={autoStartRef.current}
          onAutoStartChange={setAutoStart}
        />
      ) : (
        <>
          <section className={`recorder ${recording ? "is-recording" : ""}`}>
            <div className="timer" aria-live="polite">
              {recording ? formatDuration(now - status.startedAt) : "Ready"}
            </div>
            <button
              type="button"
              className="record-button"
              onClick={recording ? stop : start}
              aria-label={recording ? "Stop recording" : "Start recording"}
            >
              <span className={recording ? "icon-stop" : "icon-record"} />
            </button>
            <p className="hint">
              {recording
                ? recorder.kind === "browser"
                  ? "Keep this tab open while recording. The note uploads when you stop."
                  : "Keeps recording with the screen off. Stop here, from the tile or the notification."
                : "Tap to record"}
            </p>
            {error && <p className="error">{error}</p>}
            {recorder.kind === "none" && <p className="error">This browser cannot record audio. Use the phone app.</p>}
            {recorder.kind === "fake" && <p className="dev-note">Dev mode: fake recorder</p>}
          </section>

          <p className={`sync-line tone-${summary.tone}`}>{summary.text}</p>

          <RecordingList recordings={recordings} activeId={status.id} audioSrc={recorder.audioSrc} onDelete={remove} />
        </>
      )}
    </main>
  );
}
