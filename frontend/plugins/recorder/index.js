import { registerPlugin } from "@capacitor/core";

// Native side: android/src/main/java/io/github/faradox/murmur/recorder/RecorderPlugin.java
//
// Recording:
//   start()                      -> { requested: true }   recording starts async, see "stateChange"
//   stop()                       -> {}
//   getStatus()                  -> Status
//   list()                       -> { recordings: Recording[] }   newest first
//   delete({ id })               -> {}
//   setLabels({ id, description, tags })  -> {}   queues a metadata upload
//   markLabeled({ id })          -> {}   out of the inbox without labels, nothing uploaded
// delete() also moves a note that reached the server to the server's trash (next upload pass).
// Tags:
//   getTags()                    -> { tags: { name, color }[] }   cached, works offline
//   refreshTags()                -> { tags }   from the server; rejects offline
// Pairing and upload:
//   getPairing()                 -> Pairing
//   pair({ server, code, name }) -> Pairing   (the device token stays native)
//   unpair()                     -> {}
//   syncNow()                    -> SyncStatus   (runs an upload pass right away)
//   getSyncStatus()              -> SyncStatus
// Events:
//   "stateChange"                -> Status
//   "syncChange"                 -> SyncStatus
//
// Status: { recording, id, startedAt, lastEvent, lastError, lastFinishedId }
//   lastEvent: "idle" | "started" | "stopped" | "discarded" | "failed"
// Recording: { id, recorded_at, recorded_tz, duration_ms, mime, size_bytes, description, tags,
//              state: "recording" | "done" | "interrupted",
//              sync: "recording" | "pending" | "uploaded" | "error", labeled,
//              meta_sync_error, audio_sync_error, audio_deleted, uri (while audio is local) }
// Pairing: { paired, server, deviceId, deviceName, authFailed }
// SyncStatus: { running, lastResult, lastError, lastRunAt, pending, errors }
export const MurmurRecorder = registerPlugin("MurmurRecorder");
