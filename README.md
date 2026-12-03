# murmur

A private voice-note recorder. An Android app records in one tap and files
every note on your own server; a web UI on the server lets you label,
browse, search, play and transcribe them. Transcription runs locally with
Whisper, so no audio leaves your server.

- **Capture in one tap.** Opening the app or tapping its Quick Settings tile
  starts recording right away, also from the lock screen. Recording goes on
  with the screen off; stop from the tile, the notification or the app.
  Haptic feedback, so you never need to look.
- **Offline first.** Notes are queued on the phone and uploaded in the
  background when there is a connection, retried forever, never duplicated.
- **Label now or later.** An optional sheet after stopping for a
  description and tags; unlabeled notes wait in an inbox, on the phone and
  on the web.
- **Manage on the laptop.** Inbox, list with tag and text search, calendar,
  tags with per-tag policies, trash with 30 days to restore, a player with
  keyboard control, and recording in the browser.
- **Local transcription.** faster-whisper on the server's CPU, automatic for
  every new note. Several transcripts per note, editable, with timestamps.
- **Private by design.** One user. Audio is encrypted at rest (AES-256-GCM).
  The phone's token can only add notes, never read the archive. No
  analytics, no third-party requests.

murmur is a personal project in daily use: one user, Android only, tested
on Android 14. Its design, the data model, the API and every decision are in
the [spec](docs/spec.md).

## How it fits together

```
 Android app (Capacitor + a Java plugin)       browser
   |  /api/device/* (device token)               |  everything else (web login)
   v                                             v
 your reverse proxy with HTTPS (e.g. nginx) -----+
   |                                             |
   v                                             v
 murmur-backend (FastAPI) ---- Postgres      murmur-frontend (static web UI)
   |
   | data dir: encrypted audio
   v
 murmur-worker (transcription with faster-whisper, one job at a time)
```

## Try it locally

Needs Docker with Compose.

```sh
make run-dev    # backend on :8000 (SQLite, fixed dev key, no login) + web UI on :3000
```

- Manage UI: http://localhost:3000/
- Capture screen with a fake recorder: http://localhost:3000/capture.html
- API docs (development only): http://localhost:8000/api/docs
- `make test` runs the backend tests in the running dev container.

The dev setup has no transcription worker; the Transcribe buttons queue jobs
that stay queued.

Without Docker (Python 3.12, Node 22):

```sh
cd backend && pip install -r requirements-dev.txt && mkdir -p data
export ENVIRONMENT=development DATABASE_URL=sqlite:///data/murmur-dev.db \
  ENCRYPTION_KEY=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA= AUTH_MODE=none
alembic upgrade head && python main.py     # :8000
python -m pytest -q                        # tests

cd frontend && npm install && npm run dev  # :3000, proxies /api to :8000
```

## Run it on a server

You need a Linux server with Docker, a domain name and HTTPS (the phone app
only talks to `https://` addresses). The transcription worker is capped at
2 CPUs and 1.5 GB of memory by default; the `small` model fits in that.

1. **Settings.** `cp .env.sample .env`, then fill in at least:
   - `MURMUR_ENCRYPTION_KEY`: `openssl rand -base64 32`. **Back it up apart
     from the data**: without it every note is unreadable.
   - The web login (see below). The simplest is `MURMUR_AUTH_MODE=basic`
     with a `MURMUR_MANAGE_PASSWORD` of 12 or more characters.
2. **Start.** `make run localdb=1` builds the images and starts the web UI,
   backend, worker and a bundled Postgres. Or point `MURMUR_DATABASE_URL`
   at a Postgres database of your own and use `make run`. Database
   migrations run on every backend start.
3. **Reverse proxy.** The web UI listens on `127.0.0.1:8097`, the backend on
   `127.0.0.1:8098`. Send `/api/` to the backend (body limit 100 MB) and
   everything else to the web UI, over HTTPS:
   [`docs/nginx.example.conf`](docs/nginx.example.conf).
4. **Pair the phone.** Build and install the app (next section), open the
   web UI, **Devices**, **Pair a device**, and type the code into the app's
   **Device** tab.

Recordings land in `./data` and Whisper models (downloaded on first use,
about 0.5 GB for `small`) in `./models`, unless `MURMUR_DATA_DIR` and
`MURMUR_MODELS_DIR` say otherwise. `make logs` shows the container logs,
`make stop` stops everything.

**Backups**: the data dir, a dump of the database (`pg_dump murmur`) and,
kept separately, the encryption key.

**Updating**: pull, then `make build && make run` (add `localdb=1` if you
use the bundled Postgres).

### Web login

`MURMUR_AUTH_MODE` decides how the web UI and its API log in. The phone
always uses its own device token, whatever the mode.

| Mode | Login | Settings |
|---|---|---|
| `proxy` (default) | Your reverse proxy logs in (Authelia, oauth2-proxy, nginx `auth_basic`, ...) and passes the user as `Remote-User` plus a shared secret as `X-Proxy-Secret` | `MURMUR_PROXY_SECRET`, `MURMUR_ALLOWED_USER` |
| `basic` | The backend asks for HTTP Basic auth itself | `MURMUR_MANAGE_PASSWORD` (12+ characters), optional `MURMUR_ALLOWED_USER` as the user name |
| `none` | No login. Only for a backend nobody else can reach (localhost, VPN) | - |

With `proxy`, put every route except `/api/device/*` behind the login. The
backend refuses to start in production with a mode that is missing its
settings.

### Configuration

Everything is set through environment variables (or `.env`) with the
`MURMUR_` prefix; `docker-compose.yml` passes them on to the containers.

| Variable | Default | Meaning |
|---|---|---|
| `MURMUR_ENCRYPTION_KEY` | (required) | Base64 of 32 random bytes; encrypts the audio files |
| `MURMUR_ENCRYPTION_KEY_ID` | `k1` | Stored with each file, so a new key can be introduced later |
| `MURMUR_AUTH_MODE` | `proxy` | `proxy`, `basic` or `none`, see above |
| `MURMUR_PROXY_SECRET` | | `proxy`: the secret the reverse proxy sends as `X-Proxy-Secret` |
| `MURMUR_ALLOWED_USER` | | `proxy`: the one `Remote-User` let in. `basic`: the user name (empty: any) |
| `MURMUR_MANAGE_PASSWORD` | | `basic`: the password |
| `MURMUR_DATABASE_URL` | the bundled `db` | `postgresql://user:password@host:5432/murmur` |
| `MURMUR_POSTGRES_USER`, `_PASSWORD`, `_DB` | `murmur` | The bundled Postgres (`localdb=1`). Change the URL along with them |
| `MURMUR_DATA_DIR` | `./data` | Encrypted recordings (environment or `local.mk`, not `.env`) |
| `MURMUR_MODELS_DIR` | `./models` | Whisper models (environment or `local.mk`, not `.env`) |
| `MURMUR_WHISPER_MODEL` | `small` | `tiny`, `base` or `small`; the setting in the web UI overrides it |
| `MURMUR_DETECT_LANGUAGES` | `de,en` | Languages auto-detection chooses from; tags can set others |
| `MURMUR_WHISPER_THREADS` | `2` | CPU threads per transcription |
| `MURMUR_WORKER_CPUS`, `MURMUR_WORKER_MEMORY` | `2`, `1500m` | Limits of the worker container |
| `MURMUR_FRONTEND_PORT`, `MURMUR_BACKEND_PORT` | `8097`, `8098` | Ports on `127.0.0.1` for the reverse proxy |
| `MURMUR_LOG_LEVEL` | `INFO` | Never logs audio, transcripts or descriptions |

A `docker-compose.override.yml` next to `docker-compose.yml` (not in git)
is picked up automatically, e.g. to join an existing Docker network.

## Build the phone app

The APK is built on your computer with the Android SDK; no Android Studio
needed. Requirements: Node 22, JDK 21, the Android SDK with platform 36 and
build-tools (`ANDROID_HOME`, default `/opt/Android/SDK`). The app runs on
Android 7 and later; recording as Opus needs Android 10 (older versions
record AAC).

```sh
cp frontend/.env.sample frontend/.env.local   # optional: prefill your server's address
make install       # npm install
make keystore      # once: the signing key, default ~/.android/murmur-release.jks
make apk           # build and sign build/murmur.apk (asks for the keystore password)
make install-apk   # install over USB (adb, USB debugging on)
```

Or copy `build/murmur.apk` to the phone and open it there. Back up the
keystore: Android only installs updates signed with the same key, and
reinstalling deletes notes not yet uploaded.

Personal build settings go into an untracked `local.mk` next to the
Makefile:

```make
KEYSTORE = /path/to/your-release.jks
KEY_ALIAS = murmur
# Your own application id, for a fork or to keep updating an earlier install
APP_ID = com.example.murmur
```

On the phone: allow notifications and the microphone on first start, then
add the murmur tile to Quick Settings. `make logcat` follows the
recorder's and uploader's log while the phone is connected.

## Development

- [`docs/spec.md`](docs/spec.md): the spec, milestones and decisions log.
- [`AGENTS.md`](AGENTS.md): layout, ground rules and how to verify a change,
  for people and coding agents alike.
- `make help` lists every command.

## License

[MIT](LICENSE)
