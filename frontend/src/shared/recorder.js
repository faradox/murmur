import { Capacitor } from "@capacitor/core";
import { MurmurRecorder } from "murmur-recorder";
import { browserRecorder } from "./browserRecorder.js";

// One interface for the capture screens, whatever records underneath:
//   native   the Java plugin (phone)
//   fake     an in-memory stand-in for `npm run dev` in a desktop browser
//   browser  MediaRecorder in the laptop browser, uploads through the manage API
//   none     a browser without MediaRecorder

export const isNative = Capacitor.isNativePlatform();

function listen(event, callback) {
  const handle = MurmurRecorder.addListener(event, callback);
  return () => handle.then((h) => h.remove());
}

function nativeRecorder() {
  return {
    kind: "native",
    start: () => MurmurRecorder.start(),
    stop: () => MurmurRecorder.stop(),
    getStatus: () => MurmurRecorder.getStatus(),
    list: async () => (await MurmurRecorder.list()).recordings,
    remove: (id) => MurmurRecorder.delete({ id }),
    setLabels: (id, description, tags) => MurmurRecorder.setLabels({ id, description, tags }),
    markLabeled: (id) => MurmurRecorder.markLabeled({ id }),
    getTags: async () => (await MurmurRecorder.getTags()).tags,
    refreshTags: async () => (await MurmurRecorder.refreshTags()).tags,
    audioSrc: (recording) => (recording.uri ? Capacitor.convertFileSrc(recording.uri) : ""),
    onStateChange: (callback) => listen("stateChange", callback),
    getPairing: () => MurmurRecorder.getPairing(),
    pair: (server, code, name) => MurmurRecorder.pair({ server, code, name }),
    unpair: () => MurmurRecorder.unpair(),
    syncNow: () => MurmurRecorder.syncNow(),
    getSyncStatus: () => MurmurRecorder.getSyncStatus(),
    onSyncChange: (callback) => listen("syncChange", callback),
  };
}

function fakeRecorder() {
  const listeners = new Set();
  const syncListeners = new Set();
  const recordings = [];
  let status = { recording: false, lastEvent: "idle" };
  let pairing = { paired: false };
  let sync = { running: false, lastResult: "idle", pending: 0, errors: 0 };
  const emit = (next) => {
    status = next;
    listeners.forEach((callback) => callback(status));
  };
  const emitSync = (next) => {
    sync = { ...sync, ...next };
    syncListeners.forEach((callback) => callback(sync));
  };
  return {
    kind: "fake",
    async start() {
      if (status.recording) return { requested: true };
      const id = `FAKE${Date.now()}`;
      setTimeout(() => emit({ recording: true, id, startedAt: Date.now(), lastEvent: "started" }), 150);
      return { requested: true };
    },
    async stop() {
      if (!status.recording) return;
      recordings.unshift({
        id: status.id,
        recorded_at: new Date(status.startedAt).toISOString(),
        recorded_tz: Intl.DateTimeFormat().resolvedOptions().timeZone,
        duration_ms: Date.now() - status.startedAt,
        mime: "audio/ogg",
        size_bytes: 0,
        state: "done",
        sync: "pending",
        labeled: false,
        tags: [],
        uri: "",
      });
      emit({ recording: false, lastEvent: "stopped", lastFinishedId: status.id });
      emitSync({ pending: recordings.filter((r) => r.sync === "pending").length });
    },
    getStatus: async () => status,
    list: async () => [...recordings],
    async remove(id) {
      const index = recordings.findIndex((r) => r.id === id);
      if (index >= 0) recordings.splice(index, 1);
    },
    async setLabels(id, description, tags) {
      const recording = recordings.find((r) => r.id === id);
      Object.assign(recording, { description, tags, labeled: true, sync: "pending" });
    },
    async markLabeled(id) {
      recordings.find((r) => r.id === id).labeled = true;
    },
    getTags: async () => [
      { name: "todo", color: null },
      { name: "mindful", color: "#4f9d69" },
      { name: "quote", color: null },
      { name: "garden", color: null },
      { name: "tounsi", color: "#d6343a" },
      { name: "private", color: null },
    ],
    refreshTags: () => Promise.reject(new Error("offline")),
    audioSrc: () => "",
    onStateChange(callback) {
      listeners.add(callback);
      return () => listeners.delete(callback);
    },
    getPairing: async () => pairing,
    async pair(server, code, name) {
      if (!server.startsWith("https://")) throw new Error("The server address must start with https://");
      if (code.replace(/\W/g, "").length !== 8) throw new Error("Invalid or expired pairing code");
      pairing = { paired: true, server, deviceId: "FAKEDEVICE", deviceName: name, authFailed: false };
      return pairing;
    },
    async unpair() {
      pairing = { paired: false };
    },
    async syncNow() {
      if (!pairing.paired) {
        emitSync({ lastResult: "not_paired" });
        return sync;
      }
      recordings.forEach((r) => (r.sync = "uploaded"));
      emitSync({ lastResult: "done", lastRunAt: new Date().toISOString(), pending: 0 });
      return sync;
    },
    getSyncStatus: async () => sync,
    onSyncChange(callback) {
      syncListeners.add(callback);
      return () => syncListeners.delete(callback);
    },
  };
}

function unavailableRecorder() {
  const fail = () => Promise.reject(new Error("This browser cannot record audio."));
  return {
    kind: "none",
    start: fail,
    stop: fail,
    getStatus: async () => ({ recording: false, lastEvent: "idle" }),
    list: async () => [],
    remove: fail,
    setLabels: fail,
    markLabeled: fail,
    getTags: async () => [],
    refreshTags: fail,
    audioSrc: () => "",
    onStateChange: () => () => {},
    getPairing: async () => ({ paired: false }),
    pair: fail,
    unpair: fail,
    syncNow: fail,
    getSyncStatus: async () => ({ running: false, pending: 0, errors: 0 }),
    onSyncChange: () => () => {},
  };
}

export const recorder = isNative
  ? nativeRecorder()
  : import.meta.env.DEV
    ? fakeRecorder()
    : window.MediaRecorder && navigator.mediaDevices
      ? browserRecorder()
      : unavailableRecorder();
