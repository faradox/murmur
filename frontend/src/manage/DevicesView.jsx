import { useCallback, useEffect, useState } from "react";
import { api } from "../shared/api.js";

function formatDate(iso) {
  return new Date(iso).toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function PairingCode({ code, expiresAt, onDone }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const left = Math.max(0, Math.round((new Date(expiresAt).getTime() - now) / 1000));
  return (
    <div className="pairing">
      <p>In the murmur app on the phone, open Device and enter:</p>
      <div className="pairing-code">{code}</div>
      <p className="muted">
        {left > 0
          ? `Valid for ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}, once.`
          : "Expired. Create a new one."}
      </p>
      <button type="button" className="ghost" onClick={onDone}>
        Done
      </button>
    </div>
  );
}

export default function DevicesView() {
  const [devices, setDevices] = useState([]);
  const [pairing, setPairing] = useState(null);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    try {
      setDevices((await api.listDevices()).devices);
    } catch (e) {
      setError(e.message);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const createCode = async () => {
    setError(null);
    try {
      setPairing(await api.createPairingCode());
    } catch (e) {
      setError(e.message);
    }
  };

  const revoke = async (device) => {
    if (!window.confirm(`Revoke "${device.name}"? It can no longer upload until paired again.`)) return;
    try {
      await api.revokeDevice(device.id);
    } catch (e) {
      setError(e.message);
    }
    load();
  };

  return (
    <section>
      <div className="section-head">
        <h2>Devices</h2>
        {!pairing && (
          <button type="button" className="primary" onClick={createCode}>
            Pair a device
          </button>
        )}
      </div>
      {error && <p className="error">{error}</p>}
      {pairing && (
        <PairingCode
          code={pairing.code}
          expiresAt={pairing.expires_at}
          onDone={() => {
            setPairing(null);
            load();
          }}
        />
      )}
      <table className="devices">
        <thead>
          <tr>
            <th>Name</th>
            <th>Paired</th>
            <th>Last used</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {devices.map((device) => (
            <tr key={device.id} className={device.revoked_at ? "revoked" : ""}>
              <td>{device.name}</td>
              <td>{formatDate(device.created_at)}</td>
              <td>{formatDate(device.last_used_at)}</td>
              <td>
                {device.revoked_at ? (
                  "revoked"
                ) : (
                  <button type="button" className="ghost danger" onClick={() => revoke(device)}>
                    Revoke
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {devices.length === 0 && <p className="empty">No devices paired yet.</p>}
    </section>
  );
}
