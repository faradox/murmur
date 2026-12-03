import { useState } from "react";
import { recorder } from "../shared/recorder.js";
import { readLastServer, writeLastServer } from "./settings.js";

function formatTime(iso) {
  if (!iso) return "never";
  return new Date(iso).toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

// Pairing, upload status and settings.
export default function DevicePanel({ pairing, sync, onChanged, autoStart, onAutoStartChange }) {
  const [server, setServer] = useState(readLastServer);
  const [code, setCode] = useState("");
  const [name, setName] = useState("Phone");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [auto, setAuto] = useState(autoStart);

  const pair = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await recorder.pair(server.trim(), code.trim(), name.trim());
      writeLastServer(server.trim());
      setCode("");
      await recorder.syncNow();
    } catch (e) {
      setError(e.message);
    }
    setBusy(false);
    onChanged();
  };

  const unpair = async () => {
    if (!window.confirm("Unpair this phone? Notes not uploaded yet stay on the phone.")) return;
    await recorder.unpair();
    onChanged();
  };

  const syncNow = async () => {
    setBusy(true);
    setError(null);
    try {
      await recorder.syncNow();
    } catch (e) {
      setError(e.message);
    }
    setBusy(false);
    onChanged();
  };

  const toggleAuto = () => {
    setAuto(!auto);
    onAutoStartChange(!auto);
  };

  const needsPairing = !pairing.paired || pairing.authFailed;

  return (
    <section className="panel">
      {needsPairing ? (
        <form className="card" onSubmit={pair}>
          <h2>Pair with the server</h2>
          <p className="muted">
            In murmur on your laptop, open Devices and create a pairing code. It is valid for 5
            minutes.
          </p>
          {pairing.authFailed && (
            <p className="error">The server no longer accepts this phone. Pair it again.</p>
          )}
          <label className="field">
            <span>Server</span>
            <input
              type="url"
              value={server}
              onChange={(e) => setServer(e.target.value)}
              autoCapitalize="none"
              autoCorrect="off"
              inputMode="url"
            />
          </label>
          <label className="field">
            <span>Pairing code</span>
            <input
              className="code-input"
              value={code}
              onChange={(e) => setCode(e.target.value.toUpperCase())}
              placeholder="ABCD-EFGH"
              autoCapitalize="characters"
              autoCorrect="off"
              autoComplete="off"
            />
          </label>
          <label className="field">
            <span>Name of this device</span>
            <input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} />
          </label>
          {error && <p className="error">{error}</p>}
          <button type="submit" className="primary" disabled={busy || !code.trim()}>
            {busy ? "Pairing..." : "Pair"}
          </button>
        </form>
      ) : (
        <div className="card">
          <h2>Paired</h2>
          <dl className="facts">
            <dt>Server</dt>
            <dd>{pairing.server}</dd>
            <dt>Device</dt>
            <dd>{pairing.deviceName}</dd>
            <dt>Waiting to upload</dt>
            <dd>{sync.pending}</dd>
            {sync.errors > 0 && (
              <>
                <dt>Refused by the server</dt>
                <dd>{sync.errors}</dd>
              </>
            )}
            <dt>Last upload run</dt>
            <dd>
              {formatTime(sync.lastRunAt)}
              {sync.lastError ? ` (${sync.lastError})` : ""}
            </dd>
          </dl>
          {error && <p className="error">{error}</p>}
          <div className="row">
            <button type="button" className="primary" onClick={syncNow} disabled={busy || sync.running}>
              {busy || sync.running ? "Uploading..." : "Upload now"}
            </button>
            <button type="button" className="secondary" onClick={unpair}>
              Unpair
            </button>
          </div>
        </div>
      )}

      <div className="card">
        <h2>Settings</h2>
        <label className="toggle">
          <input type="checkbox" checked={auto} onChange={toggleAuto} />
          <span>Start recording when the app opens</span>
        </label>
      </div>
    </section>
  );
}
