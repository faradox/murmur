package io.github.faradox.murmur.recorder;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.WindowManager;
import androidx.core.content.ContextCompat;

/**
 * Invisible activity launched by the Quick Settings tile. Android 14 lets an app start using the
 * microphone only while one of its activities is visible, so this stays up (transparent, also over
 * the lock screen) until the recording service reports that it started, then closes.
 */
public class StartRecordingActivity extends Activity implements RecorderService.Listener {

    private static final long MAX_WAIT_MS = 3000;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private boolean requested;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (Build.VERSION.SDK_INT >= 27) {
            setShowWhenLocked(true);
        } else {
            getWindow().addFlags(WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (requested) {
            return;
        }
        requested = true;

        if (RecorderService.isRecording()) {
            RecorderService.stop();
            finish();
            return;
        }
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            // First run: the permission prompt lives in the app.
            Intent launch = getPackageManager().getLaunchIntentForPackage(getPackageName());
            if (launch != null) {
                startActivity(launch);
            }
            finish();
            return;
        }
        RecorderService.addListener(this);
        RecorderService.start(this);
        handler.postDelayed(this::finish, MAX_WAIT_MS);
    }

    @Override
    public void onRecorderStateChanged() {
        finish();
    }

    @Override
    protected void onDestroy() {
        RecorderService.removeListener(this);
        handler.removeCallbacksAndMessages(null);
        super.onDestroy();
    }
}
