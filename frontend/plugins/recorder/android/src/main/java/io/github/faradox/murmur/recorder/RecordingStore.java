package io.github.faradox.murmur.recorder;

import android.content.Context;
import android.media.MediaMetadataRetriever;
import android.net.Uri;
import android.util.Log;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * Recordings in the app's private no-backup storage: {@code recordings/<id>.<ext>} plus a
 * {@code <id>.json} sidecar with the metadata and the upload state. The sidecar is written when
 * recording starts, so a recording cut short by a crash or a killed app is still found and listed.
 * The store is also the upload queue: {@link Syncer} uploads whatever the sidecars say is pending.
 *
 * <p>Sync fields in the sidecar:
 * <ul>
 *   <li>{@code meta_version} / {@code meta_synced_version}: metadata is pending while synced &lt; version.
 *   <li>{@code audio_synced_at}: when the server confirmed the audio; local audio is deleted
 *       {@link #RETENTION_DAYS} days later ({@code audio_deleted}).
 *   <li>{@code meta_sync_error} / {@code audio_sync_error}: the server refused that part for good
 *       (shown, not retried; new labels clear the metadata error).
 * </ul>
 */
final class RecordingStore {

    static final String STATE_RECORDING = "recording";
    static final String STATE_DONE = "done";
    static final String STATE_INTERRUPTED = "interrupted";
    static final int RETENTION_DAYS = 7;

    private static final String TAG = "MurmurStore";

    private final File dir;

    RecordingStore(Context context) {
        // No-backup storage: private recordings must not end up in Google's cloud backup.
        dir = new File(context.getNoBackupFilesDir(), "recordings");
        File legacy = new File(context.getFilesDir(), "recordings");
        if (!dir.exists() && legacy.isDirectory() && !legacy.renameTo(dir)) {
            Log.e(TAG, "Cannot move " + legacy + " to " + dir);
        }
        if (!dir.isDirectory() && !dir.mkdirs()) {
            Log.e(TAG, "Cannot create " + dir);
        }
    }

    File audioFile(String id, String ext) {
        return new File(dir, id + "." + ext);
    }

    File audioFile(JSONObject meta) {
        return new File(dir, meta.optString("file"));
    }

    synchronized void write(JSONObject meta) throws IOException {
        File target = metaFile(meta.optString("id"));
        File tmp = new File(dir, target.getName() + ".tmp");
        try (FileOutputStream out = new FileOutputStream(tmp)) {
            out.write(meta.toString().getBytes(StandardCharsets.UTF_8));
            out.getFD().sync();
        }
        if (!tmp.renameTo(target)) {
            throw new IOException("Cannot move " + tmp + " to " + target);
        }
    }

    synchronized JSONObject read(String id) {
        File file = metaFile(id);
        if (!file.isFile()) {
            return null;
        }
        try {
            return new JSONObject(new String(Files.readAllBytes(file.toPath()), StandardCharsets.UTF_8));
        } catch (IOException | JSONException e) {
            Log.e(TAG, "Unreadable metadata " + file, e);
            return null;
        }
    }

    /** All recordings, newest first, each with a {@code uri} for playback while audio is local. */
    synchronized List<JSONObject> list() {
        List<JSONObject> result = new ArrayList<>();
        File[] files = dir.listFiles((d, name) -> name.endsWith(".json"));
        if (files == null) {
            return result;
        }
        for (File file : files) {
            JSONObject meta = read(file.getName().substring(0, file.getName().length() - 5));
            if (meta == null) {
                continue;
            }
            File audio = audioFile(meta);
            try {
                if (audio.isFile()) {
                    meta.put("uri", Uri.fromFile(audio).toString());
                    meta.put("size_bytes", audio.length());
                }
                meta.put("sync", syncState(meta));
            } catch (JSONException e) {
                continue;
            }
            result.add(meta);
        }
        // ULIDs sort by time.
        result.sort((a, b) -> b.optString("id").compareTo(a.optString("id")));
        return result;
    }

    synchronized boolean delete(String id) {
        JSONObject meta = read(id);
        boolean deleted = metaFile(id).delete();
        if (meta != null) {
            deleted |= audioFile(meta).delete();
        }
        return deleted;
    }

    /** Marks sidecars still in state "recording" as interrupted, except the active one. */
    synchronized void recoverInterrupted(String activeId) {
        for (JSONObject meta : list()) {
            String id = meta.optString("id");
            if (!STATE_RECORDING.equals(meta.optString("state")) || id.equals(activeId)) {
                continue;
            }
            try {
                strip(meta);
                meta.put("state", STATE_INTERRUPTED);
                Long duration = probeDurationMs(audioFile(meta));
                meta.put("duration_ms", duration == null ? JSONObject.NULL : duration);
                meta.put("meta_updated_at", Instant.now().toString());
                write(meta);
            } catch (IOException | JSONException e) {
                Log.e(TAG, "Cannot recover " + id, e);
            }
        }
    }

    // --- Labels and sync state ---

    /** Description and tags from the label sheet; queues a metadata upload. */
    synchronized JSONObject setLabels(String id, String description, JSONArray tags) throws IOException, JSONException {
        JSONObject meta = read(id);
        if (meta == null) {
            throw new IOException("No recording " + id);
        }
        meta.put("description", description == null ? JSONObject.NULL : description);
        meta.put("tags", tags == null ? new JSONArray() : tags);
        meta.put("labeled", true);
        meta.remove("meta_sync_error");
        meta.put("meta_version", meta.optInt("meta_version", 1) + 1);
        meta.put("meta_updated_at", Instant.now().toString());
        write(meta);
        return meta;
    }

    /** Out of the phone's inbox without labels (e.g. labeled on the web); uploads nothing. */
    synchronized void markLabeled(String id) throws IOException, JSONException {
        JSONObject meta = read(id);
        if (meta != null && !meta.optBoolean("labeled")) {
            meta.put("labeled", true);
            write(meta);
        }
    }

    /**
     * Discard: the audio goes now, the sidecar stays until {@link Syncer} has moved the note to
     * the server's trash. Returns false when nothing ever reached the server, so the caller can
     * delete the recording outright.
     */
    synchronized boolean markDiscarded(String id) throws IOException, JSONException {
        JSONObject meta = read(id);
        if (meta == null) {
            return false;
        }
        if (!audioFile(meta).delete() && audioFile(meta).exists()) {
            Log.w(TAG, "Could not delete audio of " + id);
        }
        meta.put("discarded", true);
        meta.put("audio_deleted", true);
        write(meta);
        return reachedServer(meta);
    }

    synchronized void markMetaSynced(String id, int version) throws IOException, JSONException {
        JSONObject meta = read(id);
        if (meta != null && version > meta.optInt("meta_synced_version", 0)) {
            meta.put("meta_synced_version", version);
            write(meta);
        }
    }

    synchronized void markAudioSynced(String id) throws IOException, JSONException {
        JSONObject meta = read(id);
        if (meta != null && meta.isNull("audio_synced_at")) {
            meta.put("audio_synced_at", Instant.now().toString());
            write(meta);
        }
    }

    /** {@code part}: "meta" or "audio". */
    synchronized void markSyncError(String id, String part, String message) throws IOException, JSONException {
        JSONObject meta = read(id);
        if (meta != null) {
            meta.put(part + "_sync_error", message);
            write(meta);
        }
    }

    /** Deletes local audio the server has had for longer than the retention period. */
    synchronized void deleteUploadedAudio() {
        Instant cutoff = Instant.now().minusSeconds(RETENTION_DAYS * 24L * 3600);
        for (JSONObject meta : list()) {
            String syncedAt = meta.optString("audio_synced_at", "");
            if (syncedAt.isEmpty() || "null".equals(syncedAt) || meta.optBoolean("audio_deleted")) {
                continue;
            }
            try {
                if (Instant.parse(syncedAt).isBefore(cutoff)) {
                    if (!audioFile(meta).delete()) {
                        Log.w(TAG, "Could not delete audio of " + meta.optString("id"));
                    }
                    strip(meta);
                    meta.put("audio_deleted", true);
                    write(meta);
                }
            } catch (RuntimeException | IOException | JSONException e) {
                Log.e(TAG, "Cleanup failed for " + meta.optString("id"), e);
            }
        }
    }

    static boolean reachedServer(JSONObject meta) {
        return meta.optInt("meta_synced_version", 0) > 0 || !meta.isNull("audio_synced_at");
    }

    static boolean needsMetaSync(JSONObject meta) {
        return !meta.optBoolean("discarded") && meta.isNull("meta_sync_error") && meta.optInt("meta_synced_version", 0) < meta.optInt("meta_version", 1);
    }

    static boolean needsAudioSync(JSONObject meta) {
        return meta.isNull("audio_sync_error") && meta.isNull("audio_synced_at") && !meta.optBoolean("audio_deleted");
    }

    /** "recording" | "discarding" | "error" | "pending" | "uploaded" */
    static String syncState(JSONObject meta) {
        if (STATE_RECORDING.equals(meta.optString("state"))) {
            return "recording";
        }
        if (meta.optBoolean("discarded")) {
            return "discarding";
        }
        if (needsMetaSync(meta) || needsAudioSync(meta)) {
            return "pending";
        }
        return meta.isNull("meta_sync_error") && meta.isNull("audio_sync_error") ? "uploaded" : "error";
    }

    /** Removes the fields list() adds, before writing a listed object back. */
    private static void strip(JSONObject meta) {
        meta.remove("uri");
        meta.remove("size_bytes");
        meta.remove("sync");
    }

    private static Long probeDurationMs(File audio) {
        MediaMetadataRetriever retriever = new MediaMetadataRetriever();
        try {
            retriever.setDataSource(audio.getAbsolutePath());
            String value = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION);
            return value == null ? null : Long.parseLong(value);
        } catch (RuntimeException e) {
            return null;
        } finally {
            try {
                retriever.release();
            } catch (IOException ignored) {
                // Nothing to clean up.
            }
        }
    }

    private File metaFile(String id) {
        return new File(dir, id + ".json");
    }
}
