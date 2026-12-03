package io.github.faradox.murmur.recorder;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.media.MediaRecorder;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.Log;
import androidx.core.app.NotificationCompat;
import androidx.core.app.ServiceCompat;
import androidx.core.content.ContextCompat;
import java.io.File;
import java.io.IOException;
import java.time.Instant;
import java.util.Set;
import java.util.TimeZone;
import java.util.concurrent.CopyOnWriteArraySet;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * Records one note at a time as a foreground service of type microphone, so recording goes on
 * with the screen off. State lives in static fields: the plugin, the tile and the start activity
 * all run in the same process and read it directly.
 */
public class RecorderService extends Service {

    static final String ACTION_START = "io.github.faradox.murmur.recorder.START";
    static final String ACTION_STOP = "io.github.faradox.murmur.recorder.STOP";
    static final String EXTRA_FROM_TILE = "fromTile";

    static final String EVENT_IDLE = "idle";
    static final String EVENT_STARTED = "started";
    static final String EVENT_STOPPED = "stopped";
    static final String EVENT_DISCARDED = "discarded";
    static final String EVENT_FAILED = "failed";

    /** Matches the 100 MB upload limit on the server (about 7 hours at 32 kbps). */
    static final long MAX_FILE_BYTES = 100L * 1024 * 1024;

    private static final String TAG = "MurmurRecorder";
    private static final String CHANNEL_ID = "murmur_recording";
    private static final int NOTIFICATION_ID = 4711;
    private static final int BITRATE = 32_000;
    private static final int SAMPLE_RATE = 48_000;

    interface Listener {
        /** Called on the main thread after every state change. */
        void onRecorderStateChanged();
    }

    private static final Set<Listener> listeners = new CopyOnWriteArraySet<>();
    private static RecorderService instance;
    private static volatile String currentId;
    private static volatile long startedAtMs;
    private static volatile String lastEvent = EVENT_IDLE;
    private static volatile String lastError;
    private static volatile String lastFinishedId;

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private RecordingStore store;
    private MediaRecorder recorder;
    private PowerManager.WakeLock wakeLock;
    private JSONObject meta;
    private long startedElapsed;

    // --- Static API for the plugin, the tile and the start activity ---

    static void start(Context context) {
        start(context, false);
    }

    /** {@code fromTile}: started straight from the tile, without a visible activity. */
    static void start(Context context, boolean fromTile) {
        Intent intent = new Intent(context, RecorderService.class).setAction(ACTION_START).putExtra(EXTRA_FROM_TILE, fromTile);
        ContextCompat.startForegroundService(context, intent);
    }

    /** Stops the running recording. Must be called on the main thread. */
    static void stop() {
        if (instance != null) {
            instance.stopRecording();
        }
    }

    static boolean isRecording() {
        return currentId != null;
    }

    static String currentId() {
        return currentId;
    }

    static long startedAtMs() {
        return startedAtMs;
    }

    static String lastEvent() {
        return lastEvent;
    }

    static String lastError() {
        return lastError;
    }

    static String lastFinishedId() {
        return lastFinishedId;
    }

    static void addListener(Listener listener) {
        listeners.add(listener);
    }

    static void removeListener(Listener listener) {
        listeners.remove(listener);
    }

    // --- Service ---

    @Override
    public void onCreate() {
        super.onCreate();
        instance = this;
        store = new RecordingStore(this);
        createChannel();
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        String action = intent == null ? null : intent.getAction();
        if (ACTION_STOP.equals(action)) {
            if (isRecording()) {
                stopRecording();
            } else {
                stopSelf();
            }
        } else if (ACTION_START.equals(action)) {
            if (!isRecording()) {
                startRecording(intent.getBooleanExtra(EXTRA_FROM_TILE, false));
            }
        }
        return START_NOT_STICKY;
    }

    @Override
    public void onDestroy() {
        if (isRecording()) {
            stopRecording();
        }
        instance = null;
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    // --- Recording ---

    private void startRecording(boolean fromTile) {
        // startForeground must come first and fast, even if recording then fails.
        try {
            int type = Build.VERSION.SDK_INT >= 30 ? ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE : 0;
            ServiceCompat.startForeground(this, NOTIFICATION_ID, buildNotification(System.currentTimeMillis()), type);
        } catch (RuntimeException e) {
            // Android 14: not allowed to use the microphone from the background.
            if (fromTile) {
                // The tile falls back to starting through StartRecordingActivity from now on.
                RecordTileService.markDirectStartFailed(this);
                fail("The tile could not start recording directly. Tap it again.", e);
            } else {
                fail("Android did not allow recording right now: " + e.getMessage(), e);
            }
            return;
        }
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            fail("Microphone permission missing. Open murmur once to grant it.", null);
            return;
        }

        String id = Ulid.next();
        boolean ogg = Build.VERSION.SDK_INT >= 29;
        String ext = ogg ? "ogg" : "m4a";
        File file = store.audioFile(id, ext);
        long now = System.currentTimeMillis();

        try {
            recorder = Build.VERSION.SDK_INT >= 31 ? new MediaRecorder(this) : new MediaRecorder();
            recorder.setAudioSource(MediaRecorder.AudioSource.MIC);
            if (ogg) {
                recorder.setOutputFormat(MediaRecorder.OutputFormat.OGG);
                recorder.setAudioEncoder(MediaRecorder.AudioEncoder.OPUS);
            } else {
                recorder.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4);
                recorder.setAudioEncoder(MediaRecorder.AudioEncoder.AAC);
            }
            recorder.setAudioChannels(1);
            recorder.setAudioSamplingRate(SAMPLE_RATE);
            recorder.setAudioEncodingBitRate(BITRATE);
            recorder.setMaxFileSize(MAX_FILE_BYTES);
            recorder.setOutputFile(file.getAbsolutePath());
            recorder.setOnInfoListener((mr, what, extra) -> {
                if (what == MediaRecorder.MEDIA_RECORDER_INFO_MAX_FILESIZE_REACHED) {
                    mainHandler.post(this::stopRecording);
                }
            });
            recorder.setOnErrorListener((mr, what, extra) -> mainHandler.post(() -> fail("Recorder error " + what + "/" + extra, null)));

            meta = new JSONObject();
            meta.put("id", id);
            meta.put("recorded_at", Instant.ofEpochMilli(now).toString());
            meta.put("recorded_tz", TimeZone.getDefault().getID());
            meta.put("duration_ms", JSONObject.NULL);
            meta.put("mime", ogg ? "audio/ogg" : "audio/mp4");
            meta.put("file", file.getName());
            meta.put("state", RecordingStore.STATE_RECORDING);
            store.write(meta);

            recorder.prepare();
            recorder.start();
        } catch (IOException | JSONException | RuntimeException e) {
            releaseRecorder();
            if (meta != null) {
                store.delete(id);
                meta = null;
            }
            fail("Could not start recording: " + e.getMessage(), e);
            return;
        }

        startedElapsed = SystemClock.elapsedRealtime();
        startedAtMs = now;
        currentId = id;
        acquireWakeLock();
        // Refresh the notification so the chronometer starts at the real start time.
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm != null) {
            nm.notify(NOTIFICATION_ID, buildNotification(now));
        }
        Haptics.started(this);
        publish(EVENT_STARTED, null);
    }

    private void stopRecording() {
        if (recorder == null || meta == null) {
            shutDown();
            return;
        }
        String id = currentId;
        long durationMs = SystemClock.elapsedRealtime() - startedElapsed;
        boolean ok = true;
        try {
            recorder.stop();
        } catch (RuntimeException e) {
            // Thrown when stopped before any audio was written: nothing usable.
            ok = false;
        }
        releaseRecorder();
        currentId = null;

        if (ok) {
            try {
                meta.put("state", RecordingStore.STATE_DONE);
                meta.put("duration_ms", durationMs);
                meta.put("meta_updated_at", Instant.now().toString());
                store.write(meta);
            } catch (IOException | JSONException e) {
                Log.e(TAG, "Cannot finalize metadata for " + id, e);
            }
            lastFinishedId = id;
            Haptics.stopped(this);
            SyncJobService.schedule(this);
            publish(EVENT_STOPPED, null);
        } else {
            store.delete(id);
            Haptics.error(this);
            publish(EVENT_DISCARDED, "Too short, nothing was recorded.");
        }
        meta = null;
        shutDown();
    }

    private void fail(String message, Throwable error) {
        Log.e(TAG, message, error);
        String id = currentId;
        releaseRecorder();
        currentId = null;
        if (meta != null) {
            // Keep what was recorded so far; the store lists it as interrupted.
            try {
                meta.put("state", RecordingStore.STATE_INTERRUPTED);
                meta.put("duration_ms", SystemClock.elapsedRealtime() - startedElapsed);
                meta.put("meta_updated_at", Instant.now().toString());
                store.write(meta);
                lastFinishedId = id;
                SyncJobService.schedule(this);
            } catch (IOException | JSONException e) {
                Log.e(TAG, "Cannot mark " + id + " as interrupted", e);
            }
            meta = null;
        }
        Haptics.error(this);
        publish(EVENT_FAILED, message);
        shutDown();
    }

    private void releaseRecorder() {
        if (recorder != null) {
            recorder.release();
            recorder = null;
        }
        if (wakeLock != null && wakeLock.isHeld()) {
            wakeLock.release();
        }
        wakeLock = null;
    }

    private void shutDown() {
        ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE);
        stopSelf();
    }

    private void acquireWakeLock() {
        // OxygenOS is quick to freeze the CPU with the screen off; keep it awake while recording.
        PowerManager pm = getSystemService(PowerManager.class);
        if (pm == null) {
            return;
        }
        wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "murmur:recording");
        wakeLock.acquire(8 * 60 * 60 * 1000L);
    }

    private void publish(String event, String error) {
        lastEvent = event;
        lastError = error;
        RecordTileService.refresh(this);
        mainHandler.post(() -> {
            for (Listener listener : listeners) {
                listener.onRecorderStateChanged();
            }
        });
    }

    // --- Notification ---

    private void createChannel() {
        if (Build.VERSION.SDK_INT < 26) {
            return;
        }
        NotificationChannel channel = new NotificationChannel(CHANNEL_ID, "Recording", NotificationManager.IMPORTANCE_LOW);
        channel.setDescription("Shown while murmur is recording");
        channel.setShowBadge(false);
        channel.setLockscreenVisibility(Notification.VISIBILITY_PUBLIC);
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm != null) {
            nm.createNotificationChannel(channel);
        }
    }

    private Notification buildNotification(long startedAt) {
        Intent stopIntent = new Intent(this, RecorderService.class).setAction(ACTION_STOP);
        PendingIntent stop = PendingIntent.getService(this, 1, stopIntent, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);

        NotificationCompat.Builder builder = new NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.drawable.murmur_ic_mic)
            .setContentTitle("murmur is recording")
            .setContentText("Tap to stop")
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setSilent(true)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
            .setWhen(startedAt)
            .setShowWhen(true)
            .setUsesChronometer(true)
            // Tapping anywhere stops; a service intent also works on the lock screen without unlocking.
            .setContentIntent(stop)
            .addAction(0, "Stop", stop);
        return builder.build();
    }
}
