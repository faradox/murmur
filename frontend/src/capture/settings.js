// Per-device conveniences. Storage can be unavailable; the defaults then apply.

const AUTO_START_KEY = "murmur.autoStart";
const SERVER_KEY = "murmur.lastServer";

// Prefill for the pairing form, set at build time (VITE_DEFAULT_SERVER, e.g. in
// frontend/.env.local). Empty means the user types the server URL once.
export const DEFAULT_SERVER = import.meta.env.VITE_DEFAULT_SERVER || "";

function read(key) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch {
    // Not persisted; fine.
  }
}

export const readAutoStart = () => read(AUTO_START_KEY) !== "off";
export const writeAutoStart = (on) => write(AUTO_START_KEY, on ? "on" : "off");
export const readLastServer = () => read(SERVER_KEY) || DEFAULT_SERVER;
export const writeLastServer = (server) => write(SERVER_KEY, server);
