package io.github.faradox.murmur.recorder;

import android.annotation.SuppressLint;
import android.app.PendingIntent;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;
import java.util.Locale;

/**
 * Quick Settings tile: tap to start recording (also on the lock screen), tap again to stop.
 *
 * <p>The tile starts the recording service directly, which needs no unlock. Should Android refuse
 * the microphone that way, the service marks it and later taps go through
 * StartRecordingActivity, which works but asks for the PIN on a locked phone.
 */
public class RecordTileService extends TileService implements RecorderService.Listener {

    private static final String PREFS = "murmur_tile";
    private static final String KEY_DIRECT_START_FAILED = "direct_start_failed";

    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable ticker = new Runnable() {
        @Override
        public void run() {
            updateTile();
            if (RecorderService.isRecording()) {
                handler.postDelayed(this, 1000);
            }
        }
    };

    /** Asks the system to refresh the tile after a state change. */
    static void refresh(Context context) {
        try {
            TileService.requestListeningState(context, new ComponentName(context, RecordTileService.class));
        } catch (RuntimeException ignored) {
            // Tile not added to Quick Settings: nothing to refresh.
        }
    }

    static void markDirectStartFailed(Context context) {
        prefs(context).edit().putBoolean(KEY_DIRECT_START_FAILED, true).apply();
    }

    private static SharedPreferences prefs(Context context) {
        return context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    @Override
    public void onStartListening() {
        super.onStartListening();
        RecorderService.addListener(this);
        restartTicker();
    }

    @Override
    public void onStopListening() {
        RecorderService.removeListener(this);
        handler.removeCallbacks(ticker);
        super.onStopListening();
    }

    @Override
    public void onRecorderStateChanged() {
        restartTicker();
    }

    @SuppressLint("StartActivityAndCollapseDeprecated")
    @Override
    public void onClick() {
        super.onClick();
        if (RecorderService.isRecording()) {
            RecorderService.stop();
            return;
        }
        if (!prefs(this).getBoolean(KEY_DIRECT_START_FAILED, false)) {
            try {
                RecorderService.start(this, true);
                return;
            } catch (RuntimeException e) {
                // Background start refused outright: fall back to the activity right away.
                markDirectStartFailed(this);
            }
        }
        Intent intent = new Intent(this, StartRecordingActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        if (Build.VERSION.SDK_INT >= 34) {
            PendingIntent pending = PendingIntent.getActivity(this, 0, intent, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
            startActivityAndCollapse(pending);
        } else {
            startActivityAndCollapse(intent);
        }
    }

    private void restartTicker() {
        handler.removeCallbacks(ticker);
        handler.post(ticker);
    }

    private void updateTile() {
        Tile tile = getQsTile();
        if (tile == null) {
            return;
        }
        boolean recording = RecorderService.isRecording();
        tile.setState(recording ? Tile.STATE_ACTIVE : Tile.STATE_INACTIVE);
        tile.setLabel("murmur");
        if (Build.VERSION.SDK_INT >= 29) {
            tile.setSubtitle(recording ? elapsed() : "Tap to record");
        }
        tile.updateTile();
    }

    private static String elapsed() {
        long seconds = Math.max(0, (System.currentTimeMillis() - RecorderService.startedAtMs()) / 1000);
        return String.format(Locale.ROOT, "%d:%02d", seconds / 60, seconds % 60);
    }
}
