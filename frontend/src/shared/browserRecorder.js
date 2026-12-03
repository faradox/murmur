// Recording in the laptop browser (spec 3.1): MediaRecorder while the tab is
// open, uploaded right away through the manage API (web login). Same
// interface as the phone plugin, kept in memory: closing the tab drops notes
// that have not been uploaded yet (the page warns before that).

const MIME_TYPES = ["audio/ogg;codecs=opus", "audio/webm;codecs=opus", "audio/webm", "audio/mp4"];
const CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";

export function ulid(now = Date.now()) {
  let time = "";
  for (let t = now, i = 0; i < 10; i++, t = Math.floor(t / 32)) time = CROCKFORD[t % 32] + time;
  const random = crypto.getRandomValues(new Uint8Array(16));
  return time + [...random].map((b) => CROCKFORD[b % 32]).join("");
}

async function sha256Hex(blob) {
  const digest = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

class Refused extends Error {}

async function send(method, path, { json, blob, headers } = {}) {
  let res;
  try {
    res = await fetch(`/api${path}`, {
      method,
      credentials: "same-origin",
      headers: json ? { "Content-Type": "application/json" } : headers,
      body: json ? JSON.stringify(json) : blob,
    });
  } catch {
    throw new Error("Server not reachable");
  }
  if (res.ok) return res;
  let detail = `HTTP ${res.status}`;
  try {
    detail = (await res.json()).detail || detail;
  } catch {
    // nginx's own 401: the login session ran out. Reloading would lose the notes.
    if (res.status === 401) throw new Error("Login expired: log in again in another tab, then Upload now");
  }
  if (res.status >= 500 || res.status === 408 || res.status === 429) throw new Error(detail);
  throw new Refused(detail);
}

export function browserRecorder() {
  const listeners = new Set();
  const syncListeners = new Set();
  const recordings = [];
  let status = { recording: false, lastEvent: "idle" };
  let sync = { running: false, lastResult: "idle", lastError: null, pending: 0, errors: 0 };
  let active = null;

  const emit = (next) => {
    status = next;
    listeners.forEach((callback) => callback(status));
  };
  const counts = () => ({
    pending: recordings.filter((r) => r.sync === "pending").length,
    errors: recordings.filter((r) => r.sync === "error").length,
  });
  const emitSync = (next) => {
    sync = { ...sync, ...next, ...counts() };
    syncListeners.forEach((callback) => callback(sync));
  };
  const publicCopy = ({ blob, metaVersion, metaSynced, audioSynced, ...rest }) => rest;

  async function uploadOne(r) {
    const base = `/captures/${r.id}`;
    if (r.metaSynced < r.metaVersion) {
      const version = r.metaVersion;
      await send("PUT", base, {
        json: {
          recorded_at: r.recorded_at,
          recorded_tz: r.recorded_tz,
          duration_ms: r.duration_ms,
          description: r.description,
          tags: r.tags,
          meta_updated_at: r.meta_updated_at,
        },
      });
      r.metaSynced = version;
    }
    if (!r.audioSynced) {
      const sha = await sha256Hex(r.blob);
      await send("PUT", `${base}/audio`, {
        blob: r.blob,
        headers: { "Content-Type": r.mime, "X-Content-SHA256": sha },
      });
      r.audioSynced = true;
    }
  }

  async function syncNow() {
    if (sync.running) return sync;
    emitSync({ running: true });
    let lastError = null;
    // A few passes: labels saved during an upload are picked up by the next one.
    for (let pass = 0; pass < 3 && !lastError; pass++) {
      const pending = recordings.filter((r) => r.sync === "pending");
      if (pending.length === 0) break;
      for (const r of pending) {
        try {
          await uploadOne(r);
          r.sync = r.metaSynced < r.metaVersion ? "pending" : "uploaded";
        } catch (e) {
          if (e instanceof Refused) {
            r.sync = "error";
            r.meta_sync_error = e.message;
          } else {
            lastError = e.message;
            break;
          }
        }
      }
    }
    emitSync({
      running: false,
      lastResult: lastError ? "retry" : "done",
      lastError,
      lastRunAt: new Date().toISOString(),
    });
    return sync;
  }

  window.addEventListener("beforeunload", (event) => {
    if (status.recording || recordings.some((r) => r.sync === "pending")) event.preventDefault();
  });

  return {
    kind: "browser",
    async start() {
      if (status.recording || active) return { requested: true };
      let stream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      } catch {
        throw new Error("No microphone access. Allow it for this site in the browser.");
      }
      const mimeType = MIME_TYPES.find((type) => window.MediaRecorder?.isTypeSupported(type));
      const media = new MediaRecorder(stream, mimeType ? { mimeType, audioBitsPerSecond: 32000 } : undefined);
      const chunks = [];
      const id = ulid();
      const startedAt = Date.now();
      active = media;
      media.ondataavailable = (event) => event.data.size && chunks.push(event.data);
      media.onstop = () => {
        stream.getTracks().forEach((track) => track.stop());
        active = null;
        const blob = new Blob(chunks, { type: media.mimeType || "audio/webm" });
        const recordedAt = new Date(startedAt).toISOString();
        recordings.unshift({
          id,
          recorded_at: recordedAt,
          recorded_tz: Intl.DateTimeFormat().resolvedOptions().timeZone,
          duration_ms: Date.now() - startedAt,
          mime: blob.type.split(";")[0],
          size_bytes: blob.size,
          description: null,
          tags: [],
          labeled: false,
          state: "done",
          sync: "pending",
          meta_updated_at: recordedAt,
          uri: URL.createObjectURL(blob),
          blob,
          metaVersion: 1,
          metaSynced: 0,
          audioSynced: false,
        });
        emit({ recording: false, lastEvent: "stopped", lastFinishedId: id });
        syncNow();
      };
      media.start(1000);
      emit({ recording: true, id, startedAt, lastEvent: "started" });
      return { requested: true };
    },
    async stop() {
      if (active && active.state !== "inactive") active.stop();
    },
    getStatus: async () => status,
    list: async () => recordings.map(publicCopy),
    async remove(id) {
      const index = recordings.findIndex((r) => r.id === id);
      if (index < 0) return;
      const r = recordings[index];
      if (r.metaSynced > 0 || r.audioSynced) await send("DELETE", `/captures/${id}`);
      URL.revokeObjectURL(r.uri);
      recordings.splice(index, 1);
      emitSync({});
    },
    async setLabels(id, description, tags) {
      const r = recordings.find((x) => x.id === id);
      Object.assign(r, {
        description,
        tags,
        labeled: true,
        sync: "pending",
        meta_sync_error: null,
        metaVersion: r.metaVersion + 1,
        meta_updated_at: new Date().toISOString(),
      });
      syncNow();
    },
    async markLabeled(id) {
      recordings.find((r) => r.id === id).labeled = true;
    },
    getTags: async () => [],
    async refreshTags() {
      const res = await send("GET", "/tags");
      return (await res.json()).tags.map(({ name, color }) => ({ name, color }));
    },
    audioSrc: (recording) => recording.uri || "",
    onStateChange(callback) {
      listeners.add(callback);
      return () => listeners.delete(callback);
    },
    getPairing: async () => ({ paired: true, browser: true }),
    pair: () => Promise.reject(new Error("The browser needs no pairing")),
    unpair: async () => {},
    syncNow,
    getSyncStatus: async () => sync,
    onSyncChange(callback) {
      syncListeners.add(callback);
      return () => syncListeners.delete(callback);
    },
  };
}
