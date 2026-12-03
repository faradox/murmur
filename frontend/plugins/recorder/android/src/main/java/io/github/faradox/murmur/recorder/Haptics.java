package io.github.faradox.murmur.recorder;

import android.content.Context;
import android.media.AudioAttributes;
import android.os.Build;
import android.os.VibrationAttributes;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.os.VibratorManager;

/**
 * Feedback you can feel without looking: one buzz on start, two on stop, a long one on error.
 * Uses the alarm usage so the buzz also comes through in silent mode; the user just pressed
 * something and needs to know whether it worked.
 */
final class Haptics {

    private Haptics() {}

    static void started(Context context) {
        vibrate(context, new long[] { 0, 70 });
    }

    static void stopped(Context context) {
        vibrate(context, new long[] { 0, 70, 120, 70 });
    }

    static void error(Context context) {
        vibrate(context, new long[] { 0, 500 });
    }

    private static void vibrate(Context context, long[] pattern) {
        Vibrator vibrator;
        if (Build.VERSION.SDK_INT >= 31) {
            VibratorManager manager = (VibratorManager) context.getSystemService(Context.VIBRATOR_MANAGER_SERVICE);
            vibrator = manager == null ? null : manager.getDefaultVibrator();
        } else {
            vibrator = (Vibrator) context.getSystemService(Context.VIBRATOR_SERVICE);
        }
        if (vibrator == null || !vibrator.hasVibrator()) {
            return;
        }
        VibrationEffect effect = VibrationEffect.createWaveform(pattern, -1);
        if (Build.VERSION.SDK_INT >= 33) {
            vibrator.vibrate(effect, VibrationAttributes.createForUsage(VibrationAttributes.USAGE_ALARM));
        } else {
            vibrator.vibrate(effect, new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM).build());
        }
    }
}
