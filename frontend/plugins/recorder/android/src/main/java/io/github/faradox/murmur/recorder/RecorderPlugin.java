package io.github.faradox.murmur.recorder;

import android.Manifest;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import com.getcapacitor.JSArray;
import com.getcapacitor.JSObject;
import com.getcapacitor.PermissionState;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import com.getcapacitor.annotation.Permission;
import com.getcapacitor.annotation.PermissionCallback;
import java.io.IOException;
import java.security.GeneralSecurityException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Bridge to the web layer. The JS side is plugins/recorder/index.js. */
@CapacitorPlugin(
    name = "MurmurRecorder",
    permissions = {
        @Permission(alias = RecorderPlugin.MICROPHONE, strings = { Manifest.permission.RECORD_AUDIO }),
        @Permission(alias = RecorderPlugin.NOTIFICATIONS, strings = { "android.permission.POST_NOTIFICATIONS" }),
    }
)
public class RecorderPlugin extends Plugin implements RecorderService.Listener, Syncer.Listener {

    static final String MICROPHONE = "microphone";
    static final String NOTIFICATIONS = "notifications";

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final ExecutorService network = Executors.newSingleThreadExecutor();
    private RecordingStore store;

    @Override
    public void load() {
        store = new RecordingStore(getContext());
        store.recoverInterrupted(RecorderService.currentId());
        RecorderService.addListener(this);
        Syncer.addListener(this);
        SyncJobService.schedule(getContext());
    }

    @Override
    protected void handleOnDestroy() {
        RecorderService.removeListener(this);
        Syncer.removeListener(this);
        network.shutdown();
        super.handleOnDestroy();
    }

    @Override
    public void onRecorderStateChanged() {
        notifyListeners("stateChange", status());
    }

    @Override
    public void onSyncChanged() {
        notifyListeners("syncChange", syncStatus());
    }

    // --- Recording ---

    @PluginMethod
    public void start(PluginCall call) {
        if (getPermissionState(MICROPHONE) != PermissionState.GRANTED) {
            // Notifications are optional (recording works without), so ask for both at once.
            String[] aliases = Build.VERSION.SDK_INT >= 33 ? new String[] { MICROPHONE, NOTIFICATIONS } : new String[] { MICROPHONE };
            requestPermissionForAliases(aliases, call, "afterPermissions");
            return;
        }
        startRecording(call);
    }

    @PermissionCallback
    private void afterPermissions(PluginCall call) {
        if (getPermissionState(MICROPHONE) != PermissionState.GRANTED) {
            call.reject("Microphone permission denied", "PERMISSION_DENIED");
            return;
        }
        startRecording(call);
    }

    private void startRecording(PluginCall call) {
        if (!RecorderService.isRecording()) {
            RecorderService.start(getContext());
        }
        JSObject result = new JSObject();
        result.put("requested", true);
        call.resolve(result);
    }

    @PluginMethod
    public void stop(PluginCall call) {
        mainHandler.post(() -> {
            RecorderService.stop();
            call.resolve();
        });
    }

    @PluginMethod
    public void getStatus(PluginCall call) {
        call.resolve(status());
    }

    @PluginMethod
    public void list(PluginCall call) {
        JSArray recordings = new JSArray();
        for (JSONObject meta : store.list()) {
            if (!meta.optBoolean("discarded")) {
                recordings.put(meta);
            }
        }
        JSObject result = new JSObject();
        result.put("recordings", recordings);
        call.resolve(result);
    }

    @PluginMethod
    public void delete(PluginCall call) {
        String id = call.getString("id");
        if (id == null || id.equals(RecorderService.currentId())) {
            call.reject("Cannot delete this recording");
            return;
        }
        try {
            // Anything that reached the server goes to its trash on the next upload pass.
            if (store.markDiscarded(id) || Syncer.isRunning()) {
                SyncJobService.schedule(getContext());
            } else {
                store.delete(id);
            }
            call.resolve();
        } catch (IOException | JSONException e) {
            call.reject("Could not delete: " + e.getMessage());
        }
    }

    @PluginMethod
    public void markLabeled(PluginCall call) {
        String id = call.getString("id");
        if (id == null) {
            call.reject("id required");
            return;
        }
        try {
            store.markLabeled(id);
            call.resolve();
        } catch (IOException | JSONException e) {
            call.reject("Could not update: " + e.getMessage());
        }
    }

    // --- Tags (for the label sheet's chips) ---

    /** The tag list from the last successful refresh; works offline. */
    @PluginMethod
    public void getTags(PluginCall call) {
        call.resolve(cachedTags());
    }

    /** Fetches the server's tag list and caches it; rejects when offline or not paired. */
    @PluginMethod
    public void refreshTags(PluginCall call) {
        Credentials creds = Credentials.load(getContext());
        if (creds == null || creds.authFailed) {
            call.reject("Not paired");
            return;
        }
        network.execute(() -> {
            try {
                Http.Response res = Http.json("GET", creds.server + "/api/device/tags", creds.token, null);
                if (!res.ok()) {
                    call.reject(res.error());
                    return;
                }
                JSONArray tags = new JSONObject(res.body).getJSONArray("tags");
                tagPrefs().edit().putString("tags", tags.toString()).apply();
                call.resolve(cachedTags());
            } catch (IOException | JSONException e) {
                call.reject("Server not reachable");
            }
        });
    }

    private SharedPreferences tagPrefs() {
        return getContext().getSharedPreferences("murmur_tags", Context.MODE_PRIVATE);
    }

    private JSObject cachedTags() {
        JSObject result = new JSObject();
        try {
            result.put("tags", new JSArray(tagPrefs().getString("tags", "[]")));
        } catch (JSONException e) {
            result.put("tags", new JSArray());
        }
        return result;
    }

    @PluginMethod
    public void setLabels(PluginCall call) {
        String id = call.getString("id");
        if (id == null) {
            call.reject("id required");
            return;
        }
        try {
            String description = call.getString("description");
            if (description != null && description.trim().isEmpty()) {
                description = null;
            }
            JSArray tags = call.getArray("tags", new JSArray());
            store.setLabels(id, description == null ? null : description.trim(), new JSONArray(tags.toString()));
            SyncJobService.schedule(getContext());
            call.resolve();
        } catch (IOException | JSONException e) {
            call.reject("Could not save labels: " + e.getMessage());
        }
    }

    // --- Pairing and sync ---

    @PluginMethod
    public void getPairing(PluginCall call) {
        Credentials creds = Credentials.load(getContext());
        JSObject result = new JSObject();
        result.put("paired", creds != null);
        if (creds != null) {
            result.put("server", creds.server);
            result.put("deviceId", creds.deviceId);
            result.put("deviceName", creds.deviceName);
            result.put("authFailed", creds.authFailed);
        }
        call.resolve(result);
    }

    @PluginMethod
    public void pair(PluginCall call) {
        String server = normalizeServer(call.getString("server", ""));
        String code = call.getString("code", "").trim();
        String name = call.getString("name", Build.MODEL).trim();
        if (server == null) {
            call.reject("The server address must start with https://");
            return;
        }
        if (code.isEmpty()) {
            call.reject("Enter the pairing code shown in the web app");
            return;
        }
        network.execute(() -> {
            try {
                JSONObject client = new JSONObject();
                client.put("app", "murmur-android");
                client.put("os", "Android " + Build.VERSION.RELEASE);
                client.put("model", Build.MANUFACTURER + " " + Build.MODEL);
                JSONObject body = new JSONObject();
                body.put("code", code);
                body.put("name", name.isEmpty() ? Build.MODEL : name);
                body.put("client_info", client);
                Http.Response res = Http.json("POST", server + "/api/device/pair", null, body);
                if (!res.ok()) {
                    call.reject(res.error());
                    return;
                }
                JSONObject answer = new JSONObject(res.body);
                Credentials.save(getContext(), server, answer.getString("device_id"), answer.getString("name"), answer.getString("token"));
                SyncJobService.schedule(getContext());
                JSObject result = new JSObject();
                result.put("paired", true);
                result.put("server", server);
                result.put("deviceId", answer.getString("device_id"));
                result.put("deviceName", answer.getString("name"));
                call.resolve(result);
            } catch (IOException e) {
                call.reject("Server not reachable: " + e.getMessage());
            } catch (JSONException | GeneralSecurityException e) {
                call.reject("Pairing failed: " + e.getMessage());
            }
        });
    }

    @PluginMethod
    public void unpair(PluginCall call) {
        Credentials.clear(getContext());
        call.resolve();
    }

    @PluginMethod
    public void syncNow(PluginCall call) {
        network.execute(() -> {
            Syncer.Result result = new Syncer(getContext()).run();
            if (result == Syncer.Result.RETRY) {
                SyncJobService.schedule(getContext());
            }
            call.resolve(syncStatus());
        });
    }

    @PluginMethod
    public void getSyncStatus(PluginCall call) {
        call.resolve(syncStatus());
    }

    /** "https://host/" -> "https://host"; null unless https. */
    private static String normalizeServer(String raw) {
        String server = raw.trim();
        while (server.endsWith("/")) {
            server = server.substring(0, server.length() - 1);
        }
        return server.startsWith("https://") && server.length() > "https://".length() ? server : null;
    }

    private JSObject syncStatus() {
        int pending = 0;
        int errors = 0;
        for (JSONObject meta : store.list()) {
            String state = RecordingStore.syncState(meta);
            if ("pending".equals(state)) {
                pending++;
            } else if ("error".equals(state)) {
                errors++;
            }
        }
        JSObject status = new JSObject();
        status.put("running", Syncer.isRunning());
        status.put("lastResult", Syncer.lastResult());
        status.put("lastError", Syncer.lastError());
        status.put("lastRunAt", Syncer.lastRunAt());
        status.put("pending", pending);
        status.put("errors", errors);
        return status;
    }

    private static JSObject status() {
        JSObject status = new JSObject();
        status.put("recording", RecorderService.isRecording());
        status.put("id", RecorderService.currentId());
        status.put("startedAt", RecorderService.isRecording() ? RecorderService.startedAtMs() : null);
        status.put("lastEvent", RecorderService.lastEvent());
        status.put("lastError", RecorderService.lastError());
        status.put("lastFinishedId", RecorderService.lastFinishedId());
        return status;
    }
}
