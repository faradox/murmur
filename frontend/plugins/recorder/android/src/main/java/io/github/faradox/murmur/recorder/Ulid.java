package io.github.faradox.murmur.recorder;

import java.security.SecureRandom;

/** ULID: 48 bit millisecond timestamp + 80 random bits, Crockford base32, sortable by time. */
final class Ulid {

    private static final char[] ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ".toCharArray();
    private static final SecureRandom RANDOM = new SecureRandom();

    private Ulid() {}

    static String next() {
        return of(System.currentTimeMillis(), RANDOM);
    }

    static String of(long timeMs, SecureRandom random) {
        char[] out = new char[26];
        long time = timeMs;
        for (int i = 9; i >= 0; i--) {
            out[i] = ALPHABET[(int) (time & 31)];
            time >>>= 5;
        }
        byte[] rnd = new byte[10];
        random.nextBytes(rnd);
        int bit = 0;
        for (int i = 0; i < 16; i++) {
            int value = 0;
            for (int b = 0; b < 5; b++, bit++) {
                value = (value << 1) | ((rnd[bit / 8] >> (7 - bit % 8)) & 1);
            }
            out[10 + i] = ALPHABET[value];
        }
        return new String(out);
    }
}
