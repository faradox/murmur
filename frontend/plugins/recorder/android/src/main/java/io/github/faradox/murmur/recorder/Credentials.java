package io.github.faradox.murmur.recorder;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import android.util.Log;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyStore;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/**
 * The pairing: server URL, device id and name, and the device token. The token is encrypted with
 * an AES key that lives in the Android Keystore and never leaves it; the web layer never sees it.
 */
final class Credentials {

    private static final String TAG = "MurmurCredentials";
    private static final String PREFS = "murmur_device";
    private static final String KEY_ALIAS = "murmur_device_token";

    final String server;
    final String deviceId;
    final String deviceName;
    final String token;
    final boolean authFailed;

    private Credentials(String server, String deviceId, String deviceName, String token, boolean authFailed) {
        this.server = server;
        this.deviceId = deviceId;
        this.deviceName = deviceName;
        this.token = token;
        this.authFailed = authFailed;
    }

    /** The pairing, or null if not paired (or the token cannot be decrypted, e.g. after a restore). */
    static Credentials load(Context context) {
        SharedPreferences prefs = prefs(context);
        String server = prefs.getString("server", null);
        String iv = prefs.getString("token_iv", null);
        String ct = prefs.getString("token_ct", null);
        if (server == null || iv == null || ct == null) {
            return null;
        }
        try {
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE, key(), new GCMParameterSpec(128, Base64.decode(iv, Base64.NO_WRAP)));
            String token = new String(cipher.doFinal(Base64.decode(ct, Base64.NO_WRAP)), StandardCharsets.UTF_8);
            return new Credentials(
                server,
                prefs.getString("device_id", ""),
                prefs.getString("device_name", ""),
                token,
                prefs.getBoolean("auth_failed", false)
            );
        } catch (GeneralSecurityException | IllegalArgumentException e) {
            Log.e(TAG, "Cannot decrypt the device token; pair again", e);
            return null;
        }
    }

    static void save(Context context, String server, String deviceId, String deviceName, String token)
        throws GeneralSecurityException {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, key());
        byte[] ct = cipher.doFinal(token.getBytes(StandardCharsets.UTF_8));
        prefs(context)
            .edit()
            .putString("server", server)
            .putString("device_id", deviceId)
            .putString("device_name", deviceName)
            .putString("token_iv", Base64.encodeToString(cipher.getIV(), Base64.NO_WRAP))
            .putString("token_ct", Base64.encodeToString(ct, Base64.NO_WRAP))
            .putBoolean("auth_failed", false)
            .commit();
    }

    static void clear(Context context) {
        prefs(context).edit().clear().commit();
    }

    /** The server said 401: stop uploading until paired again. */
    static void markAuthFailed(Context context) {
        prefs(context).edit().putBoolean("auth_failed", true).commit();
    }

    private static SharedPreferences prefs(Context context) {
        return context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    private static SecretKey key() throws GeneralSecurityException {
        try {
            KeyStore keyStore = KeyStore.getInstance("AndroidKeyStore");
            keyStore.load(null);
            if (keyStore.containsAlias(KEY_ALIAS)) {
                return ((KeyStore.SecretKeyEntry) keyStore.getEntry(KEY_ALIAS, null)).getSecretKey();
            }
        } catch (java.io.IOException e) {
            throw new GeneralSecurityException(e);
        }
        KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        generator.init(
            new KeyGenParameterSpec.Builder(KEY_ALIAS, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        );
        return generator.generateKey();
    }
}
