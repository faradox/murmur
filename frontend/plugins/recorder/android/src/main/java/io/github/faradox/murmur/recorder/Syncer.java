package io.github.faradox.murmur.recorder;

import android.content.Context;
import android.util.Log;
import java.io.File;
import java.io.IOException;
import java.time.Instant;
import java.util.List;
import java.util.Set;
import java.util.concurrent.CopyOnWriteArraySet;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * Uploads what the recording store says is pending: metadata first, then audio (spec 3.5).
 * Every request is idempotent on the server, so a run that dies halfway is simply repeated.
 */
final class Syncer {

    enum Result {
        DONE,
        RETRY,
        AUTH_FAILED,
        NOT_PAIRED,
        /** This recording was refused for good and marked; go on with the next one. */
        SKIPPED,
    }

    interface Listener {
        void onSyncChanged();
    }

    private static final String TAG = "MurmurSync";
    private static final Object LOCK = new Object();
    private static final Set<Listener> listeners = new CopyOnWriteArraySet<>();
    private static volatile String lastResult = "idle";
    private static volatile String lastError;
    private static volatile String lastRunAt;
    private static volatile boolean running;

    private final Context context;
    private final RecordingStore store;

    Syncer(Context context) {
        this.context = context.getApplicationContext();
        this.store = new RecordingStore(this.context);
    }

    static void addListener(Listener listener) {
        listeners.add(listener);
    }

    static void removeListener(Listener listener) {
        listeners.remove(listener);
    }

    static String lastResult() {
        return lastResult;
    }

    static String lastError() {
        return lastError;
    }

    static String lastRunAt() {
        return lastRunAt;
    }

    static boolean isRunning() {
        return running;
    }

    /** Blocking; one run at a time per process. */
    Result run() {
        synchronized (LOCK) {
            running = true;
            notifyListeners();
            Result result;
            try {
                result = runLocked();
            } catch (RuntimeException e) {
                Log.e(TAG, "Sync crashed", e);
                lastError = e.toString();
                result = Result.RETRY;
            }
            lastResult = result.name().toLowerCase();
            lastRunAt = Instant.now().toString();
            running = false;
            notifyListeners();
            return result;
        }
    }

    private Result runLocked() {
        Credentials creds = Credentials.load(context);
        if (creds == null) {
            return Result.NOT_PAIRED;
        }
        if (creds.authFailed) {
            lastError = "The server no longer accepts this device. Pair again.";
            return Result.AUTH_FAILED;
        }
        lastError = null;
        // Several passes: a recording finished during a pass is picked up by the next one.
        for (int pass = 0; pass < 5; pass++) {
            List<JSONObject> pending = pending();
            if (pending.isEmpty()) {
                store.deleteUploadedAudio();
                return Result.DONE;
            }
            for (JSONObject meta : pending) {
                Result result = syncOne(creds, meta);
                notifyListeners();
                if (result != Result.DONE) {
                    return result;
                }
            }
        }
        return Result.RETRY;
    }

    private List<JSONObject> pending() {
        List<JSONObject> all = store.list();
        all.removeIf(m -> {
            String state = RecordingStore.syncState(m);
            return !"pending".equals(state) && !"discarding".equals(state);
        });
        // Oldest first.
        all.sort((a, b) -> a.optString("id").compareTo(b.optString("id")));
        return all;
    }

    private Result syncOne(Credentials creds, JSONObject meta) {
        String id = meta.optString("id");
        String base = creds.server + "/api/device/captures/" + id;
        try {
            if (meta.optBoolean("discarded")) {
                return discard(creds, meta, base);
            }
            if (RecordingStore.needsMetaSync(meta)) {
                int version = meta.optInt("meta_version", 1);
                Http.Response res = Http.json("PUT", base, creds.token, metadataBody(meta));
                Result handled = handle(id, "meta", res);
                if (handled == Result.DONE) {
                    store.markMetaSynced(id, version);
                } else if (handled != Result.SKIPPED) {
                    return handled;
                }
                // Metadata refused for good: the audio still goes up on its own.
            }
            File audio = store.audioFile(meta);
            if (RecordingStore.needsAudioSync(meta) && audio.isFile()) {
                String mime = meta.optString("mime", "audio/ogg");
                Http.Response res = Http.putFile(base + "/audio", creds.token, audio, mime, Http.sha256(audio));
                Result handled = handle(id, "audio", res);
                if (handled == Result.DONE) {
                    store.markAudioSynced(id);
                } else if (handled != Result.SKIPPED) {
                    return handled;
                }
            }
            return Result.DONE;
        } catch (IOException | JSONException e) {
            Log.i(TAG, "Upload of " + id + " failed, will retry: " + e);
            lastError = "Server not reachable";
            return Result.RETRY;
        }
    }

    /** Moves a discarded note to the server's trash, then forgets it locally. */
    private Result discard(Credentials creds, JSONObject meta, String url) throws IOException, JSONException {
        String id = meta.optString("id");
        if (RecordingStore.reachedServer(meta)) {
            Http.Response res = Http.json("DELETE", url, creds.token, null);
            Result handled = handle(id, "delete", res);
            if (handled != Result.DONE && handled != Result.SKIPPED) {
                return handled;
            }
        }
        store.delete(id);
        return Result.DONE;
    }

    /** DONE: request succeeded. RETRY / AUTH_FAILED: stop the run. SKIPPED: refused for good. */
    private Result handle(String id, String part, Http.Response res) throws IOException, JSONException {
        if (res.ok()) {
            return Result.DONE;
        }
        if (res.code == 401) {
            Credentials.markAuthFailed(context);
            lastError = "The server no longer accepts this device. Pair again.";
            return Result.AUTH_FAILED;
        }
        if (res.code == 408 || res.code == 429 || res.code >= 500) {
            lastError = "Server error " + res.code;
            return Result.RETRY;
        }
        Log.w(TAG, "Server refused " + part + " of " + id + ": " + res.code + " " + res.body);
        store.markSyncError(id, part, res.error());
        return Result.SKIPPED;
    }

    private static JSONObject metadataBody(JSONObject meta) throws JSONException {
        JSONObject body = new JSONObject();
        body.put("recorded_at", meta.optString("recorded_at"));
        body.put("recorded_tz", meta.opt("recorded_tz"));
        body.put("duration_ms", meta.opt("duration_ms"));
        body.put("description", meta.opt("description"));
        body.put("tags", meta.optJSONArray("tags") != null ? meta.getJSONArray("tags") : new JSONArray());
        String updated = meta.optString("meta_updated_at", "");
        body.put("meta_updated_at", updated.isEmpty() ? meta.optString("recorded_at") : updated);
        return body;
    }

    private static void notifyListeners() {
        for (Listener listener : listeners) {
            listener.onSyncChanged();
        }
    }
}
