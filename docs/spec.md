# murmur: the spec

A private voice-note recorder ("Diktiergerät") that lives on the phone and
files every note on your own server. Record in seconds, label now or
later, then browse, search, transcribe and route your notes from any computer.

This document is the living spec: principles, data model, API, milestones
and the reasons behind them. What murmur is, how to run, deploy and build
it: the [README](../README.md).

**Status: M0-M3 done: capture on the phone, browsing and transcription on
the server. Next, when there is a consumer for it: M4** (see
[section 16](#16-development)). Open questions are in
[section 14](#14-open-questions), decisions in
[section 15](#15-decisions-log).

---

## Contents

1. [Pitch](#1-pitch)
2. [Principles](#2-principles)
3. [The capture app](#3-the-capture-app)
4. [Device pairing and authentication](#4-device-pairing-and-authentication)
5. [The manage UI](#5-the-manage-ui)
6. [Data model](#6-data-model)
7. [API](#7-api)
8. [Transcription](#8-transcription)
9. [Events and rules](#9-events-and-rules)
10. [Storage, encryption and backups](#10-storage-encryption-and-backups)
11. [Architecture and layout](#11-architecture-and-layout)
12. [Milestones](#12-milestones)
13. [Beyond v1: the idea backlog](#13-beyond-v1-the-idea-backlog)
14. [Open questions](#14-open-questions)
15. [Decisions log](#15-decisions-log)
16. [Development](#16-development)

---

## 1. Pitch

- **Capture**: tap the murmur icon or the murmur Quick Settings tile and it is
  already recording. Stop from the tile, the notification or the app. No
  network needed.
- **Label**: right after stopping, an optional sheet for a short description
  and tags (`mindful`, `todo`, `quote`, `garden`, `tounsi`, ...). Skip it
  and the note waits in the "unlabeled" inbox.
- **Sync**: audio and metadata go to your murmur server as soon as there
  is a connection. Retries forever, never duplicates.
- **Manage**: a locked-down web UI for the laptop: inbox, list, calendar,
  tags, search, player, editing.
- **Transcribe**: a button (and optionally automatic) that runs a local
  Whisper model on the server and stores the transcript next to the audio.
  More engines later, picked per transcription.
- **Route**: every change is an event. Rules turn events into actions in other
  apps ("tag `todo` creates a task", "tag `blog` creates a draft").

## 2. Principles

1. **Capture in seconds.** Starting a recording never needs more than one
   tap after the trigger. Nothing on the path to "recording" waits for the
   network, a login or a form.
2. **Offline first.** The phone is the source of truth until the server has
   confirmed. A note is never lost because of a dead zone, a flight or a
   server outage.
3. **Private by default.** One user. Every web route is behind the login
   service, audio is encrypted at rest, nothing leaves the server unless a tag
   policy allows it.
4. **API first.** The phone, the web UI and every future client (CLI, desktop
   recorder, MCP server, other apps) use the same HTTP API with
   scoped credentials.
5. **Generic core.** The core object is a *capture*, not a *voice note*.
   `kind=audio` is the only kind in v1, but text, photo and link captures fit
   the same model later.
6. **Suggest, never overwrite.** Machines (transcription, later LLMs) add
   data next to what the user wrote; they never silently replace it.

## 3. The capture app

Android only, built with Capacitor from the same React frontend as the
manage UI ([11.2](#112-frontend)). Phone in use: OnePlus 9, OxygenOS 14
(Android 14).

### 3.1 Starting a recording

All entry points open the same "record now" intent, so adding a new one later
(a hardware button, a widget) does not change the recording code.

| Entry point | Behavior |
|---|---|
| App icon | Opens the app and starts recording immediately. No Record button to press first. |
| Quick Settings tile | Tap: start recording, also from the lock screen without unlocking. Tile shows "recording" and the elapsed time. Tap again: stop. |
| Laptop browser (`/capture`, "Record" in the manage UI) | Same capture screen in the browser, records with `MediaRecorder` while the tab is open, uploads directly through the manage API (`PUT /api/captures/{id}` and `/audio`). Notes not uploaded yet live only in the tab; closing it asks first. |

OxygenOS 14 on the OnePlus 9 offers no way to bind the power or volume
buttons to an app (checked by hand, see [15](#15-decisions-log)). A hardware
trigger is in the backlog ([13](#13-beyond-v1-the-idea-backlog)).

**Tile mechanics.** The tile starts the recording service directly, which
needs no unlock. Android 14 only lets an app start using the microphone
while it is visible; if Android refuses the direct start, the tile remembers
that and from then on launches a transparent, UI-less activity
(`showWhenLocked`) that starts the service and closes itself. That route
works but asks for the PIN on a locked phone (seen in the M0 test, which is
why the direct start came in). Stopping needs no detour: the tile talks to
the running service directly.

### 3.2 While recording

- A foreground service of type `microphone` records, so recording continues
  with the screen off or another app in front.
- Persistent notification, visible on the lock screen: elapsed time, "Tap to
  stop". Tapping anywhere on it stops the recording (no unlock needed); the
  **Stop** button does the same.
- Haptics: one short buzz on start, two on stop, a long one on error (e.g.
  microphone taken by a phone call). You never need to look at the screen.
- Format: Opus in Ogg, mono, 32 kbps (`MediaRecorder`, `OutputFormat.OGG`,
  API 29+). About 14 MB per hour.
- Phone calls or another app taking the microphone stop the recording and
  keep what was recorded so far.
- The file is written directly into the app's private storage. A crash or a
  killed app leaves a playable partial file that is recovered on next start.

### 3.3 After recording: the label sheet

Shown when you stop from inside the app. Stopping from the tile or the
notification does not open it (no keyboard on the lock screen); those notes
go straight to the unlabeled inbox.

- Description: one free text field, single line growing to a few lines.
- Tags: chips of recently and frequently used tags, tap to toggle. A field to
  add a new tag. Tag list is synced from the server and cached.
- Buttons: **Save** and **Later**. Both queue the note immediately; the sheet
  only decides whether metadata is attached now.
- Playback of the note just recorded, and **Discard** (asks once). Discard
  deletes the note on the phone; if any part of it reached the server
  already, the next upload pass moves it to the server's trash (restorable
  for 30 days). Deleting a note from the phone's list does the same.

### 3.4 Screens

- **Record**: the start screen. Big timer, stop button, level meter.
- **Inbox**: notes not yet labeled on the phone, newest first. Tap to open
  the label sheet. Labeling here is the same as labeling right after
  recording. **Done** takes a note out of the inbox without uploading
  anything (for notes already labeled on the laptop).
- **Queue**: everything not yet confirmed by the server, with state (waiting
  for network, uploading, failed with reason). Manual "retry now".
- **Settings**: server, device name, pairing state, local retention, unpair.

No archive browsing on the phone (capture only, see [15](#15-decisions-log)).

### 3.5 Upload queue

The queue lives in native code (Java) and is drained by a JobScheduler job
(`SyncJobService`), so it runs even when the app is closed right after
labeling, and survives a reboot. The recording store is the queue: each
sidecar JSON carries its own upload state (`RecordingStore` doc comment).

- Each note gets a ULID created on the phone at record start. All uploads use
  it, so retries are harmless.
- Two kinds of jobs per note, in order: `PUT` the metadata, `PUT` the audio.
  Later label edits enqueue another metadata `PUT`. The server accepts them
  in any order ([7.1](#71-device-api)).
- Constraint: network available. Exponential backoff, no retry limit.
  `401` stops the queue and shows "pairing expired" (notes stay queued).
- Other `4xx` answers mark that part (metadata or audio) as refused, shown as
  "refused" in the list and not retried; the other part still uploads.
  Editing the labels clears a metadata refusal.
- After the server confirms the audio (checksum match), the local file is
  kept for the retention period (default 7 days) and then deleted. The
  metadata row stays locally so the inbox and queue screens stay correct.

### 3.6 Native and web split

The native part is a single Capacitor plugin in Java, roughly 500 lines:

| Native (Java) | Web (React) |
|---|---|
| Recording service, notification, haptics | All screens and the label sheet |
| Quick Settings tile and the transparent start activity | Tag cache and chips |
| Upload queue (JobScheduler), HTTP | Pairing form (server, code, device name) |
| Device token, encrypted with an Android Keystore key | Upload status display (reads from the plugin) |
| Recordings in no-backup storage (never in Google's cloud backup) | |

The web layer never sees the device token; it hands metadata to the plugin,
which queues it.

## 4. Device pairing and authentication

### 4.1 Pairing

1. Manage UI, **Devices**, **Pair a device**. The server creates a pairing
   code: random, single-use, valid for 5 minutes, stored hashed.
2. The UI shows the code (`ABCD-EFGH`). On the phone, **Device** tab: server
   (prefilled from the build setting `VITE_DEFAULT_SERVER`, see the README),
   code, device name. Typing is forgiving: case, dashes and the look-alikes
   I/L/O are normalized. (A QR code is in the backlog; pairing happens once
   per phone.)
3. The app sends `POST /api/device/pair` with the code and a device name.
4. The server burns the code and returns `device_id` and a device token
   (256 random bits). Only its SHA-256 hash is stored.
5. The plugin stores the token encrypted with an AES key that never leaves
   the Android Keystore. A restored backup cannot decrypt it, so the phone
   simply asks to pair again.

### 4.2 The device token

- Sent as `Authorization: Bearer <token>` on every `/api/device/*` request.
- **Idle expiry 90 days**: valid as long as it is used at least once every
  90 days. A phone that is used daily never has to pair again.
- Revocable per device in the manage UI, effective on the next request.
- No rotation in v1 (see [15](#15-decisions-log)).
- **Scope `capture:write`**: create captures, upload audio, update metadata
  of captures this device created, move those to the trash (discard), read
  the tag list. It cannot list, read
  or download anything else, so a lost unlocked phone does not expose the
  archive.

### 4.3 Web login

`AUTH_MODE` (backend, `config.py`) picks how the manage UI and API log in.
The phone API (`/api/device/*`) always uses device tokens.

| `AUTH_MODE` | Login | Settings |
|---|---|---|
| `proxy` (default, alias `authelia`) | A reverse proxy logs in and passes `Remote-User` plus `X-Proxy-Secret`. Works with Authelia, oauth2-proxy or plain nginx `auth_basic` | `PROXY_SECRET`, `ALLOWED_USER` |
| `basic` | The backend asks for HTTP Basic auth itself; no proxy login needed | `MANAGE_PASSWORD` (12+ characters), optional `ALLOWED_USER` as user name |
| `none` | No login. Only for a backend nobody else can reach (localhost, VPN); logs a warning in production | - |

With `proxy`, every route except `/api/device/*` sits behind the login
service (for example Authelia with passkeys), and the backend trusts the
user name the proxy passes on, guarded by the proxy secret. In `basic` mode,
serve the site over HTTPS: the password goes along with every request.

## 5. The manage UI

Desktop-first React app, served by the `murmur-frontend` container.

- **Inbox**: captures without description and without tags. The default
  landing view, so labeling debt stays visible.
- **List**: newest first, filter by tags (and/or), date range, transcript
  state, device. Each row: time, duration, description, tags, transcript
  snippet, play button.
- **Calendar**: month grid with a count and duration per day, click a day for
  its list. Uses the recording time in the phone's timezone at recording
  time.
- **Tags**: rename, merge, color, delete, and the per-tag policies
  ([6.3](#63-tag-policies)).
- **Detail** ("Open" on a note): player with speed buttons and keyboard
  control (space, arrows), transcripts with model, language, processing time
  and date; mark one preferred, edit its text (the original stays), jump to
  a timestamp, transcribe again with another model or language. A waveform
  is in the backlog.
- **Editing**: description and tags are edited in place on each note in
  the inbox and list (Ctrl+Enter saves, Escape cancels).
- **Search**: case-insensitive substring over descriptions and preferred
  transcripts (edited text when there is one).
- **Settings**: auto-transcribe on/off, default model, "Transcribe all notes
  without a transcript" (for notes from before M3), and the devices.
- **Devices**: paired devices with last use, pair a new one, revoke.
- **Trash**: "Delete" moves a note to the trash (with Undo). Trashed notes
  stay 30 days, then their audio, description and tags are purged; "Delete
  forever" in the trash does that at once. The row stays as a tombstone
  (status `purged`), so a phone retrying an old upload cannot bring it back.

## 6. Data model

PostgreSQL (database `murmur`; SQLite in development and tests), managed
with Alembic.

### 6.1 Tables

**`captures`**

| Column | Type | Notes |
|---|---|---|
| `id` | text PK | ULID from the client |
| `kind` | text | `audio` in v1 |
| `device_id` | FK, nullable | null for browser captures |
| `recorded_at` | timestamptz | start of recording, from the client |
| `recorded_tz` | text | IANA timezone of the client at recording time |
| `duration_ms` | int, nullable | known once audio arrived |
| `description` | text, nullable | |
| `status` | text | `awaiting_audio`, `ready` |
| `deleted_at` | timestamptz, nullable | soft delete (trash) |
| `meta_updated_at` | timestamptz | client timestamp of the latest metadata write, for last-write-wins |
| `created_at`, `updated_at` | timestamptz | server timestamps |
| `search` | tsvector, generated | description plus preferred transcript, `simple` configuration (mixed languages) |

**`assets`**: the files of a capture.
`id`, `capture_id`, `role` (`original`; later `waveform`, `transcode`),
`mime`, `size_bytes`, `sha256` (of the plaintext), `storage_key`, `key_id`
(which encryption key), `created_at`.

**`tags`**: `id`, `name` (lowercase, unique), `color`, policy columns
([6.3](#63-tag-policies)), `created_at`.
**`capture_tags`**: `capture_id`, `tag_id`.

**`transcripts`**: `id`, `capture_id`, `engine`, `model`, `language`
(requested), `detected_language`, `text`, `segments` (jsonb, timestamped),
`edited_text` (nullable, user correction), `preferred` (bool, at most one per
capture), `low_confidence` (bool), `processing_ms`, `cost_microcents`,
`created_at`.

**`jobs`**: Postgres-backed queue.
`id`, `type` (`transcribe`, later `webhook_delivery`, ...), `payload`
(jsonb), `status` (`queued`, `running`, `done`, `failed`), `attempts`,
`run_after`, `locked_at`, `last_error`, timestamps. Workers take jobs with
`SELECT ... FOR UPDATE SKIP LOCKED`.

**`devices`**: `id`, `name`, `token_hash`, `scopes`, `created_at`,
`last_used_at`, `revoked_at`, `client_info` (jsonb: app version, OS).
**`pairing_codes`**: `code_hash`, `expires_at`, `used_at`.

**`events`**: the outbox, see [section 9](#9-events-and-rules).

### 6.2 Tags

Flat list. A colon is allowed and has no special meaning in v1
(`project:garden`), so namespaces can be introduced later without
renaming. Tags are created on first use, from the phone or the web.

### 6.3 Tag policies

Tags carry behavior, so a single tap on the phone decides how a note is
processed later:

| Column | Default | Meaning |
|---|---|---|
| `language` | null | Language hint for transcription, e.g. `tounsi` sets `ar` |
| `cloud_allowed` | true | `false` forbids any engine that sends audio off the server (the `private` tag) |
| `engine` | null | Preferred engine/model for this tag (later, e.g. a Tunisian-tuned model) |

Rules when several tags apply: `cloud_allowed` is the AND of all tags (one
`false` wins). Language and engine are used only if all tags that set them
agree, otherwise the defaults apply.

Seeded tags: `private` (`cloud_allowed=false`), `tounsi` (`language=ar`).

## 7. API

FastAPI, JSON, all IDs are strings. Two surfaces with different
authentication.

### 7.1 Device API

`/api/device/*`, device token, not behind the web login.

| Method and path | Purpose |
|---|---|
| `POST /api/device/pair` | Exchange a pairing code for a device token (unauthenticated, rate limited) |
| `GET /api/device/me` | Token check, returns device name and scopes |
| `GET /api/device/tags` | Tag names and colors for the chips |
| `PUT /api/device/captures/{id}` | Create or update metadata (`recorded_at`, `recorded_tz`, `description`, `tags`, `meta_updated_at`) |
| `PUT /api/device/captures/{id}/audio` | Raw body upload, headers `Content-Type` and `X-Content-SHA256` |
| `DELETE /api/device/captures/{id}` | Discard: move an own capture to the trash; idempotent |

Idempotency and ordering:

- Metadata `PUT` creates the capture (status `awaiting_audio`) if it does not
  exist. A `PUT` with an older `meta_updated_at` than stored is acknowledged
  and ignored.
- Audio `PUT` creates the capture with empty metadata if needed. Same
  checksum as stored: `200`, nothing changes. Different checksum for an
  existing original: `409`. Checksum mismatch with the body: `400`.
- A device may only write captures it created (`403` otherwise).
- Body limit 100 MB (nginx and app); about 7 hours of audio.

### 7.2 Manage API

`/api/*`, the web login (`AUTH_MODE`, section 4.3; e.g. an Authelia session via nginx).

| Method and path | Purpose |
|---|---|
| `GET /api/captures` | List; filters `tags` (repeatable), `tag_mode` (`and`/`or`), `q`, `inbox`, `trash`, `device`, `day` (local day, no paging); cursor pagination with `before` |
| `GET /api/captures/calendar?month=YYYY-MM` | Per local day: counts and durations |
| `GET/PATCH/DELETE /api/captures/{id}` | Detail, edit (description, tags), move to trash; `?permanent=true` purges a trashed one |
| `POST /api/captures/{id}/restore` | Restore from trash |
| `GET /api/captures/{id}/audio` | Decrypted audio, supports `Range` |
| `PUT /api/captures/{id}` | Browser capture metadata (same rules as the device API; only captures without a device) |
| `PUT /api/captures/{id}/audio` | Browser capture upload (same rules as the device API) |
| `POST /api/captures/{id}/transcripts` | Request a transcription `{engine, model, language?}` |
| `GET /api/captures/{id}/transcripts` | All transcripts of a capture, newest first |
| `PATCH/DELETE /api/transcripts/{id}` | Set `preferred`, set `edited_text` (null: back to the original); delete (the newest remaining becomes preferred) |
| `POST /api/transcribe-missing` | Queue the default transcription for every note without one |
| `GET/PATCH /api/settings` | `auto_transcribe`, `default_model` |
| `GET/POST/PATCH/DELETE /api/tags`, `POST /api/tags/{id}/merge` | Tag management |
| `GET /api/devices`, `POST /api/devices/pairing`, `DELETE /api/devices/{id}` | Devices and pairing codes |
| `GET /api/jobs?capture={id}` | Job state for the UI |
| `GET /api/engines` | Available engines and models, and whether cloud is allowed for a capture |

## 8. Transcription

### 8.1 Engines

An engine is a class with `name`, `models`, `runs_off_server` and
`transcribe(audio_path, model, language) -> Result` (text, segments,
detected language). Engines are registered in config; the UI lists what
`GET /api/engines` returns.

| Engine | Where | When |
|---|---|---|
| `local-whisper` | Server CPU, faster-whisper, int8 | v1 |
| `remote-gpu` | A worker on a home GPU machine, pulling jobs through the API | backlog |
| Paid APIs (OpenAI, ElevenLabs, Deepgram, Mistral, ...) | Off server | backlog, blocked by `cloud_allowed=false` |

### 8.2 local-whisper

- Runs in its own container (`murmur-worker`), never in the API process, so
  a long transcription cannot slow the API down.
- Concurrency 1, thread count configurable (default 2), so the rest of the
  server stays responsive.
- Multilingual models only (`tiny`, `base`, `small`). Default `small`.
  `medium` is left out to keep the worker within a small server's memory. Models are
  downloaded once into a volume and unloaded after 2 idle minutes.
- Audio is decrypted into memory and decoded to 16 kHz mono with PyAV
  (our own `decode_audio`; faster-whisper 1.2.1's passes an option newer
  PyAV rejects); no plaintext touches the disk.
- The worker waits for the database and the backend's migrations at start.
- Container limits: 2 CPUs, 1.5 GB memory and no swap
  (`MURMUR_WORKER_CPUS`, `MURMUR_WORKER_MEMORY`). Failed runs are retried twice with a growing
  delay (2, 4 minutes), then shown as failed in the detail view.
- VAD filter on, so silence at start and end costs nothing.

### 8.3 Language

Resolved in this order:

1. Language given in the request.
2. Tag policy (`tounsi` gives `ar`).
3. Auto-detect, restricted to the configured set (default `de`, `en`): the
   detector's probabilities are taken only for those languages and the best
   one wins. Unrestricted detection on very short clips is unreliable.

**Tunisian**: Whisper has no Tunisian dialect support and transcribes it as
Arabic (in Arabic script, biased toward Modern Standard Arabic). Such
transcripts get `low_confidence=true` and a badge in the UI. A
Tunisian-tuned model is a backlog item, wired in through the tag's `engine`
policy.

### 8.4 When transcription runs

- The **Transcribe** button in the detail view, with engine, model and
  language preselected from the policies and changeable.
- **Auto-transcribe** (on by default, a setting): when audio arrives, queue
  `local-whisper` with the default model, in the same transaction as the
  audio. Only local engines ever run automatically. The language is
  resolved when the job runs, so tags added after the upload still count.
- A new transcript becomes `preferred` if the capture has none yet. Otherwise
  the user decides.

### 8.5 Privacy enforcement

`cloud_allowed` is checked twice: when the job is created (API returns
`403`) and again by the worker right before sending, so a tag added between
the two steps still wins.

## 9. Events and rules

### 9.1 Events

Every state change writes an event row in the same database transaction as
the change (outbox pattern), so no event is lost and none describes a change
that was rolled back.

Envelope:

```json
{
  "id": 1042,
  "type": "capture.tagged",
  "occurred_at": "2026-10-18T09:12:44Z",
  "capture_id": "01JB...",
  "data": { "tag": "todo" }
}
```

v1 event types:

| Type | Data |
|---|---|
| `capture.created` | `kind`, `device_id`, `recorded_at` |
| `capture.audio_ready` | `duration_ms`, `mime` |
| `capture.updated` | changed fields |
| `capture.tagged` / `capture.untagged` | `tag` |
| `capture.deleted` / `capture.restored` / `capture.purged` | |
| `transcript.created` | `transcript_id`, `engine`, `model`, `language` |
| `transcript.preferred` | `transcript_id` |
| `transcript.edited` | `transcript_id` |

Events carry IDs and small facts, never audio or transcript text. A
consumer that needs more fetches it through the API with its own scoped
token.

### 9.2 Delivery

- **Internal work** (auto-transcribe) is queued as a job directly where the
  change happens, not by reading the outbox.
- **Webhooks** (M4): subscriptions with an event-type filter, an optional
  tag filter, a target URL and a signing secret. Delivered as `POST` with an
  HMAC-SHA256 signature header, at least once, retried with backoff through
  the `jobs` table. Consumers deduplicate by event `id`.
- `GET /api/events?after=<id>` lets a pulling consumer catch up without
  webhooks.
- **Redis as a cross-app bus** (optional, when a second app wants to listen): a
  small relay publishes each outbox row to a Redis stream
  (e.g. `events`). The outbox stays the source of truth, so murmur
  works without Redis and a Redis restart loses nothing; other apps get a
  shared bus to subscribe to with consumer groups.

### 9.3 Rules

A rule is a webhook subscription with a filter, configured in the manage UI.
Examples to build against:

- `capture.tagged` with `todo`: create a task in a future todo app.
- `transcript.preferred` on a capture tagged `blog`: create a blog draft.
- `capture.tagged` with a family tag: post to a family dashboard.

Each target app gets a small receiving endpoint and a scoped murmur token to
fetch the capture. Nothing in murmur knows about the target apps.

## 10. Storage, encryption and backups

- Audio lives on disk under `MURMUR_DATA_DIR`, layout
  `audio/<last 2 chars of ULID>/<ULID>.<ext>.enc` (the last characters are
  random, so files spread evenly), never in the database.
- Each file is encrypted with AES-256-GCM in 64 KiB chunks
  (`backend/app/crypto.py` documents the format) using a key from the
  environment (`MURMUR_ENCRYPTION_KEY`, with a `key_id` in each file so it
  can be rotated). Chunks let uploads be encrypted while they stream in and
  let the backend decrypt only the range the player asks for; a truncated or
  altered file fails to decrypt.
- This mainly protects copies of the data dir (backups, snapshots, a
  misconfigured static location). It does not protect against someone with
  root on the running server, because the key is there too.
- Backups: the data dir plus a `pg_dump` of `murmur`. **The encryption key
  must be backed up separately**, or every backed-up note is unreadable.
- Purge: 30 days after a soft delete, a worker job deletes the files and
  rows and emits `capture.purged`.

## 11. Architecture and layout

### 11.1 Overview

```
 phone (Capacitor app)                     laptop browser
   |  /api/device/* (device token)           |  everything else
   v                                         v
 reverse proxy (nginx) --auth_request--> login service (e.g. Authelia)
   |
   v
 murmur-backend (FastAPI) ---- Postgres (db "murmur")
   |                              ^
   | data dir (encrypted audio)   |  jobs, events
   v                              |
 murmur-worker (jobs: transcription, purge, webhooks; faster-whisper)
```

murmur itself does not need Redis: jobs and events live in Postgres, so they
are written in the same transaction as the data they belong to. Redis comes
in as the cross-app event bus ([9.2](#92-delivery)).

### 11.2 Frontend

One Vite + React project (JSX, plain CSS, Prettier) with two entry points
sharing components and the API client:

- `index.html` (manage): the web UI, built into the `murmur-frontend` nginx
  container.
- `capture.html` (capture): the capture screens, served for the browser and
  packaged by Capacitor for Android. `vite build --mode app` builds only
  this entry, as `dist-app/index.html`, which is what Capacitor loads.
  Capacitor app id `io.github.faradox.murmur`; a build can use another
  (`APP_ID`, see the README).

All native code is one local Capacitor plugin, `frontend/plugins/recorder`
(npm package `murmur-recorder`, linked with `file:`). Its
`AndroidManifest.xml` (permissions, services, tile, start activity) is merged
into the app by the Android build, so the generated `frontend/android`
project needs no hand edits.

### 11.3 Directory layout

```
murmur/
├── backend/            # FastAPI app, Alembic, worker entry point, tests
├── frontend/
│   ├── src/
│   │   ├── manage/
│   │   ├── capture/
│   │   └── shared/     # recorder interface, API client, components
│   ├── plugins/
│   │   └── recorder/   # the Java plugin (the only native code)
│   ├── android/        # generated by `make android-init`, committed
│   ├── index.html      # manage entry
│   ├── capture.html    # capture entry
│   ├── capacitor.config.json
│   └── vite.config.js
├── docs/
│   ├── spec.md         # this document
│   └── nginx.example.conf
├── docker-compose.yml
├── Makefile
├── AGENTS.md
├── LICENSE
└── README.md
```

### 11.4 Building the APK

Uses a local Android SDK (`ANDROID_HOME`, default `/opt/Android/SDK`); no
Android Studio. `make apk` builds the app entry,
runs `cap sync`, `gradlew assembleRelease`, then aligns and signs the APK
with `apksigner` into `build/murmur.apk`. The signing step asks for the
keystore password, so no password sits in a file or the build config.

The APK is signed with a release key (`make keystore`, default
`~/.android/murmur-release.jks`) that is generated once and kept outside
git (and backed up). Android only installs updates signed with the same key;
losing it means uninstalling murmur, which deletes notes still queued on the
phone. Install by copying the APK to the phone and allowing installs from
that source.

## 12. Milestones

**M0: the phone works.** Capacitor project, the Java plugin (recording
service, notification, haptics, tile, start activity), the APK build with
the local SDK. Done when, on the OnePlus 9: the icon and the tile both start a
recording, also from the lock screen; recording survives screen off for 10
minutes; stopping from tile, notification and app works; files are playable
and survive an app kill. No server.

**M1: notes reach the server.** Backend with captures, assets, tags,
devices, pairing, events; encryption at rest; the upload queue; a minimal
manage list with playback; the nginx pattern with basic auth as the interim
login, then a login service with passkeys (Authelia) swapped in. Done
when a note recorded in flight mode shows up in the manage UI after
landing, exactly once.

**M2: labeling and browsing.** Label sheet, inbox and queue screens on the
phone; inbox, list, calendar, tags, search, trash and devices in the manage
UI (the detail view moves to M3); browser capture.

**M3: transcription.** Worker container, jobs, `local-whisper`, language
resolution, tag policies, the transcribe flow in the UI, auto-transcribe
setting.

**M4: events and rules.** Outbox in all write paths (written from M1 on, so
history exists), webhook subscriptions, signed delivery, `GET /api/events`,
the rules UI, one real consumer as proof.

## 13. Beyond v1: the idea backlog

- **Hardware trigger.** OxygenOS 14 offers none. Options: a volume-button
  listener inside murmur (accessibility service, likely screen-on only), the
  Button Mapper app, or a phone whose OS can bind a button to an app
  (Samsung's side key, Pixel's back-tap).
- **Search with embeddings.** pgvector over transcript segments, "what did I
  say about X last spring". The Postgres image may need pgvector
  added.
- **More engines.** `remote-gpu` worker on a home machine, paid APIs, a
  Tunisian-tuned model behind the `tounsi` tag.
- **LLM suggestions.** After a transcript: title, summary, suggested tags,
  extracted todos, shown as suggestions to accept.
- **More capture kinds.** Text, photo and link captures, and a share target
  so audio from other apps (e.g. messenger voice messages) can be sent to
  murmur.
- **More clients.** A CLI (`murmur add`), a desktop hotkey recorder, an MCP
  server so Claude can search the archive with a read-only token.
- **Calendar overlay.** Show notes next to CalDAV calendar events.
- **Home screen widget** and a lock-screen-friendly stop.
- **Opt-in location** per note.

## 14. Open questions

None right now. Resolved questions are in the decisions log.

## 15. Decisions log

| Date | Decision | Why |
|---|---|---|
| 2026-10-18 | Capacitor (React) app instead of native Kotlin, with one Java plugin for recording, tile and upload queue | Shared code with the web UI, no Kotlin. Background recording and uploads need native code either way |
| 2026-10-18 | No hardware button in v1 | OxygenOS 14 on the OnePlus 9 only offers camera, power menu or nothing for power double and long press; screen-off gestures are fixed; fingerprint launch is rejected |
| 2026-10-18 | App icon and Quick Settings tile start recording immediately; tile toggles | One tap, works from the lock screen, no keyboard needed |
| 2026-10-18 | Phone is capture-only, device token scoped to `capture:write` | Browsing happens on the laptop; a lost phone does not expose the archive |
| 2026-10-18 | Opaque device token, 90-day idle expiry, no rotation | Rotation can lock out a phone that loses a response while offline; revocation covers theft |
| 2026-10-18 | Web login delegated to a login proxy (e.g. Authelia with passkeys) | One login service for several apps instead of per-app password and JWT code |
| 2026-10-18 | Upload queue in native code, not in the web layer | The web view is paused when the screen locks; notes labeled and then left must still upload |
| 2026-10-18 | Jobs and events in Postgres, no Redis | Written in the same transaction as the data; one less dependency |
| 2026-10-18 | Audio encrypted at rest, served by the backend instead of nginx `X-Accel-Redirect` | nginx cannot serve encrypted files; recordings are small enough to decrypt in memory |
| 2026-10-18 | First engine: local faster-whisper `small` on the server CPU | Most notes are short; covers nearly all use cases without sending audio away |
| 2026-10-18 | Languages: auto-detect limited to de/en, `tounsi` tag sets Arabic | Short clips detect poorly; Tunisian is rare and explicitly tagged |
| 2026-10-18 | Embeddings search deferred | Beyond v1 scope |
| 2026-10-18 | Auto-transcribe every new note, local engine only; cloud engines never run automatically | Search covers everything without a click; nothing leaves the server unasked |
| 2026-10-18 | Local audio kept 7 days after the server confirmed it | Replay on the phone for a week, then no private audio lingers |
| 2026-10-18 | No recording length limit beyond the 100 MB file cap (recording stops there) | About 7 hours, more than any voice note |
| 2026-10-18 | Redis as an optional cross-app event bus, fed from murmur's Postgres outbox by a relay | Keeps murmur self-contained while other apps get one bus |
| 2026-10-18 | All native code in one local Capacitor plugin with its own manifest; APK built with the local SDK, not in Docker | The generated Android project stays untouched; no Docker image with the SDK |
| 2026-10-18 | Release APK signed with `apksigner` after the build instead of a Gradle signing config | No password in files, no edits to generated Gradle files |
| 2026-10-18 | App opening counts as "record now": on cold start, and when returning after 10 s or more; switchable ("Record on open") | Android does not reliably tell a launcher tap from a task switch |
| 2026-10-18 | Haptics use the alarm vibration usage | The confirmation must come through in silent mode |
| 2026-10-18 | Android 9 and older record AAC/M4A instead of Opus/Ogg | Opus in Ogg needs Android 10; keeps the plugin's minimum SDK equal to Capacitor's |
| 2026-10-18 | Tile starts the recording service directly, activity route only as fallback | The activity route made a locked phone ask for the PIN (M0 test) |
| 2026-10-18 | Tapping the recording notification stops the recording | Stopping is what you want from it; opening the app is one tap on the icon |
| 2026-10-18 | No interruption handling (calls, other apps taking the microphone) in v1 | Deep rabbit hole; the main flow first |
| 2026-10-18 | Upload queue on JobScheduler instead of WorkManager | Framework API: no dependency, persisted across reboots, enough for one queue |
| 2026-10-18 | The recording store doubles as the upload queue (state in each sidecar) | One source of truth; nothing to keep in step |
| 2026-10-18 | Recordings live in no-backup storage | Private audio must not land in Google's cloud backup |
| 2026-10-18 | Pairing by typed code, no QR scan in M1 | Happens once per phone; avoids a camera plugin and permission |
| 2026-10-18 | Event ids are increasing integers | Consumers page with `?after=<id>`; ULIDs are not needed there |
| 2026-10-18 | Chunked AES-GCM for audio at rest | Streamed encryption on upload, ranged decryption on playback, truncation detected |
| 2026-10-18 | nginx basic auth as the interim web login, same `Remote-User` + proxy secret contract as the login service | Lets M1 ship before the login service; the swap touches only nginx |
| 2026-10-18 | Migrations run on every backend start | Single instance; no separate migrate step to forget |
| 2026-10-19 | Purged captures stay as tombstone rows | A phone retrying an old metadata or audio upload must not resurrect a deleted note |
| 2026-10-19 | Search is a substring match on descriptions until transcripts exist | Works on SQLite and Postgres alike; the tsvector column comes with M3, when there is text worth indexing |
| 2026-10-19 | Notes are edited in place in the list; the detail view waits for M3 | Without transcripts a detail page would repeat the list row |
| 2026-10-19 | Discarding on the phone moves an uploaded note to the server trash, queued like an upload | Discard right after stop often races the upload; a recoverable trash beats an orphan or a lost note |
| 2026-10-19 | Browser capture keeps unsent notes in the tab's memory | Uploads take seconds on a laptop; IndexedDB persistence is not worth it |
| 2026-10-19 | Auto-transcribe queues its job in the upload transaction instead of an outbox consumer | Same guarantee (no audio without its job), no cursor to keep |
| 2026-10-19 | Audio decrypted and decoded in memory for Whisper | No plaintext file to clean up after a crash; notes are at most 100 MB |
| 2026-10-19 | Search stays a substring match, now including preferred transcripts | Enough for one person's notes; a tsvector index can come with embeddings |
| 2026-10-19 | Calendar days are the recording's local day in its own timezone, computed in Python | A note recorded at 00:30 on a trip belongs to that day wherever the laptop is; volumes are small |

## 16. Development

### What exists

**M0 (tested on the OnePlus 9):** recording from the app and the tile,
screen off, app killed, auto-start on open.

**M1 (deployed 2026-10-18; checklist steps 1-5 passed on the phone):**

- `backend/`: FastAPI, SQLAlchemy (async), Alembic.
  - `app/api/device.py`: pair, me, tags, metadata `PUT`, audio `PUT`
    (streamed, checksummed, encrypted while it arrives, idempotent).
  - `app/api/manage.py`: capture list (paging, tag and inbox filters), detail,
    `PATCH` description/tags, audio with `Range`, tags, devices, pairing
    codes, revoke.
  - `app/crypto.py` + `app/storage.py`: chunked AES-GCM files.
  - `app/auth.py`: device tokens (hashed, 90 day idle expiry), pairing codes,
    the proxy check (`X-Proxy-Secret` + `Remote-User`).
  - Every change writes its outbox event (`events` table) in the same
    transaction. Nothing consumes them yet (M4).
  - `tests/`: 39 tests, run against the real migration on SQLite.
- `frontend/plugins/recorder`: pairing (`Credentials`, Keystore-encrypted
  token), `Syncer` + `SyncJobService` (upload queue), `Http`, labels
  (`setLabels`, UI in M2), tile direct start, notification tap stops.
- `frontend/src/capture`: Device tab (pair, upload status, "Upload now",
  unpair, settings), upload badges per recording.
- `frontend/src/manage`: notes list with playback, devices with pairing codes
  and revoke.

**M3, transcription (running on the server since 2026-10-19):**

- `backend/app/transcription.py` (job handling, policy check, result),
  `app/whisper_engine.py` (faster-whisper, int8, VAD, language detection
  restricted to `DETECT_LANGUAGES`), `worker.py` + `Dockerfile.worker`
  (`murmur-worker`), `app/jobs.py` (queue: dedupe, claim with SKIP LOCKED,
  retry, stale requeue), `app/engines.py` (engines, tag policy),
  `app/settings_store.py`, migration `0003` (transcripts, jobs, settings).
- `app/api/transcripts.py`: engines, settings, transcribe, transcripts,
  jobs, transcribe-missing. Lists carry the preferred transcript's snippet
  and a "transcribing" flag; search covers transcripts; purging a note
  deletes its transcripts.
- `frontend/src/manage`: `DetailView.jsx`, `Player.jsx`,
  `TranscriptCard.jsx`, `SettingsView.jsx`; transcript snippets in lists.
- Verified: 61 backend tests (a fake engine through the real worker loop);
  the UI clicked through against a local backend with a stand-in engine
  (snippets, search, detail, transcribe with another model, job line, make
  preferred, timestamps, settings). The faster-whisper calls were checked
  against its source, not run: the first real run is on the server.

**M2, phone side and browser capture (tested on the phone 2026-10-19):**

- Plugin: `delete` discards (audio now, server trash on the next upload
  pass, `Syncer.discard`), `markLabeled`, `getTags`/`refreshTags` (tag list
  cached for offline use).
- `frontend/src/capture`: label sheet after an in-app stop (`LabelSheet.jsx`:
  description, tag chips with this phone's most used first, new tag,
  playback, Save/Later/Discard), Inbox and Queue tabs (`InboxQueue.jsx`).
- `frontend/src/shared/browserRecorder.js`: MediaRecorder capture for
  `/capture` in the laptop browser; `backend/app/uploads.py` holds the
  upload rules shared by `app/api/device.py` and `app/api/web_capture.py`.
- Verified: 52 backend tests; the plugin compiles; the capture screens
  clicked through with the fake recorder (sheet, chips, new tag, save,
  later, inbox, discard, done, queue); browser capture end to end in
  headless Chromium with a fake microphone (record, label, upload, playback
  from the server, delete to trash). Not verified: the Java changes on the
  phone.

**M2, manage side (deployed 2026-10-19):**

- `backend/app/api/manage.py`: list filters (tags and/or, search, day,
  trash), calendar, delete to trash, restore, delete forever.
- `backend/app/api/tags.py`: tag list with counts, create, rename, color,
  language, "local only", delete, merge. `app/api/devices.py`: devices and
  pairing (moved out of `manage.py`).
- `backend/app/trash.py`: purge of trashed notes after 30 days (a background
  task every 6 hours) and on "Delete forever".
- Migration `0002`: `tounsi` gets `language=ar` (0001 dropped it).
- `frontend/src/manage`: Inbox (default view), Notes (search, tag filter,
  click a tag to filter), Calendar (month grid, click a day), Tags, Trash,
  Devices; per note Edit/Label and Delete with Undo. The view sits in the
  URL hash.
- 49 backend tests; the UI clicked through in headless Chromium against a
  local backend (delete, undo, trash, restore, delete forever, labeling from
  the inbox, search, tag filter, calendar to day).

Verified without the server and the phone (M1): backend tests; the plugin compiles
against Android 36, Capacitor 8 and androidx.core; both web builds; a local
end-to-end run (backend under uvicorn, a script pairing and uploading like
the phone, the manage UI through the Vite proxy showing the notes, ranged
playback). Not verified: the Java upload code on a real phone, Postgres
(tests use SQLite), the Docker images and the nginx block.

### Running, building, deploying

See the [README](../README.md): local development, the server setup, the
phone app build and every setting.

### M1 test checklist

1. Laptop: the murmur site asks for the basic-auth login, shows
   an empty notes list. Devices, "Pair a device": a code appears.
2. Phone: Device tab, enter the code, Pair. The panel shows "Paired".
3. Record a note: the list badge goes from "waiting" to "uploaded" within
   seconds; the note plays on the laptop.
4. Flight mode on, record two notes (badges stay "waiting"), flight mode off:
   both upload without opening the app, and each shows up exactly once.
5. Revoke the phone on the laptop, record: the phone says pairing expired;
   pair again and the queued note uploads.
6. Tile on the locked phone: does it now start without asking for the PIN?
   Tap the notification: does it stop?

### M3 test checklist

1. `make logs-worker` on the server shows "Worker started".
2. Record a short German note on the phone: within a minute or two the
   laptop list shows its transcript; the detail view says `small ·
   German (detected)`.
3. Same in English, then a note tagged `tounsi`: Arabic script, "rough"
   badge.
4. Detail view: Transcribe with `base`: a second transcript appears;
   Make preferred; Edit the text; search finds the edited words.
5. Settings: "Transcribe all notes without a transcript" queues the older
   notes; they get transcripts one after another.
6. While the worker runs, the rest of the server stays responsive
   (`docker stats murmur-worker`: at most 200% CPU and 1.5 GB; after 2 idle
   minutes the memory drops again).

### M2 test checklist (phone)

1. Record in the app, stop with the app's button: the label sheet opens.
   Pick a tag, type a description, Save: the laptop shows both.
2. Record from the tile: no sheet; the note is in the phone's Inbox. Label
   it there.
3. Stop in the app, then Discard: on the laptop the note is in the Trash
   (if it had uploaded) or never appears.
4. Flight mode, record, label: the Queue tab lists it as waiting; flight
   mode off: it uploads, the Queue empties.
5. Laptop: "Record" in the manage UI records in the browser, the label
   sheet saves, the note shows up in Notes.
