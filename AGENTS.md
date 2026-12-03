# AGENTS.md

How to work on murmur, for people and coding agents alike. `README.md` says
what it is and how to run it; `docs/spec.md` is the reference spec
(principles, data model, API, milestones in section 12, decisions log in
section 15). This file is about changing the code safely.

## Ground rules

1. **Private notes stay private.** murmur stores private voice recordings.
   Never add logging, analytics or third-party requests that could carry
   audio, transcripts or descriptions. Request paths name notes, so the
   backend writes no access log in production.
2. **Off-server engines only when allowed.** `cloud_allowed` (a tag policy)
   is checked when a transcription job is created and again in the worker
   (spec 8.5). Only local engines ever run automatically.
3. **The phone's token can only write.** Device routes (`/api/device/*`)
   must not list, read or download anything beyond the tag list (spec 4.2).
4. **Uploads are idempotent.** Metadata and audio `PUT`s arrive in any order
   and repeat; the rules are in `backend/app/uploads.py` and spec 7.1. Purged
   notes stay as tombstones so a retry cannot bring them back.
5. **Every schema change is a new Alembic migration.** Never edit one that
   has run anywhere. Tests run the real migrations.
6. **No secrets in code, logs or tests.** Keys, passwords and the APK
   signing keystore come from the environment or untracked files
   (`.env`, `local.mk`). Never read or print them.
7. Follow the milestone order and record decisions in the spec's log.

## Layout

```text
backend/
  main.py, config.py      app factory; settings (validated at start)
  worker.py               the job runner (murmur-worker container)
  app/
    models.py, db.py      tables (SQLAlchemy 2, async)
    auth.py               device tokens, pairing codes, AUTH_MODE proxy/basic/none
    api/                  device (phone), manage, tags, devices, transcripts, web_capture
    uploads.py            upload rules shared by the phone and the browser
    crypto.py, storage.py chunked AES-GCM files (format in crypto.py)
    jobs.py               Postgres job queue (SKIP LOCKED)
    transcription.py, whisper_engine.py, engines.py
    trash.py              purge after 30 days
  alembic/versions/       migrations
  tests/                  pytest, against the real migrations on SQLite
frontend/
  index.html, capture.html  two entries: manage UI, capture screens
  src/manage/, src/capture/, src/shared/
  plugins/recorder/       the only native code: a local Capacitor plugin in Java;
                          its AndroidManifest.xml is merged into the app
  android/                generated once by `make android-init`, committed
docs/
  spec.md                 the spec
  nginx.example.conf      reverse proxy example
```

`vite build` builds the manage UI and the browser capture into `dist/`;
`vite build --mode app` builds only the capture entry, as
`dist-app/index.html`, for Capacitor.

The generated `frontend/android/` project has one hand edit: the
`applicationId` in `app/build.gradle` reads the `murmurAppId` Gradle
property (`APP_ID` in the Makefile), so a build can keep the id of an
earlier install.

## Verifying

```sh
make run-dev && make test                 # backend tests in the dev container
cd frontend && npm run build && npm run build:app
cd frontend/android && ./gradlew assembleDebug   # needs ANDROID_HOME, after npx cap sync android
```

Without Docker, the backend tests run with the packages from
`backend/requirements-dev.txt` (`cd backend && python -m pytest -q`).

The capture screens run in the browser with a fake recorder
(`/capture.html` on the dev server), so most UI changes can be checked
without a phone. What only a phone shows: the recording service, the tile,
the notification, the upload queue in the background. List what was not
verified on a phone when handing a change over.

## Conventions

- Python: Black (88 columns), async SQLAlchemy, snake_case.
- JavaScript: JSX, plain CSS, Prettier, 2-space indent, PascalCase
  components.
- Java: the plugin targets the Android SDK and Capacitor only (androidx.core
  is the one extra dependency); framework APIs over libraries.
- Keep files under 500 lines. No emojis in code, comments or logs.
- Comments say why, not what. Code comments cite the spec by section
  ("spec 7.1").
