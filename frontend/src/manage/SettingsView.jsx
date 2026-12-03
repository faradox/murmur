import { useEffect, useState } from "react";
import { api } from "../shared/api.js";
import DevicesView from "./DevicesView.jsx";

function TranscriptionSettings() {
  const [settings, setSettings] = useState(null);
  const [models, setModels] = useState([]);
  const [error, setError] = useState(null);
  const [backfilled, setBackfilled] = useState(null);

  useEffect(() => {
    Promise.all([api.getSettings(), api.engines()]).then(
      ([values, engines]) => {
        setSettings(values);
        setModels(engines.engines[0].models);
      },
      (e) => setError(e.message),
    );
  }, []);

  const backfill = async () => {
    setError(null);
    try {
      setBackfilled((await api.transcribeMissing()).queued);
    } catch (e) {
      setError(e.message);
    }
  };

  const update = async (changes) => {
    setError(null);
    try {
      setSettings(await api.updateSettings(changes));
    } catch (e) {
      setError(e.message);
    }
  };

  return (
    <section className="settings-card">
      <h2>Transcription</h2>
      {error && <p className="error">{error}</p>}
      {settings && (
        <>
          <label className="check">
            <input
              type="checkbox"
              checked={settings.auto_transcribe}
              onChange={(event) => update({ auto_transcribe: event.target.checked })}
            />
            Transcribe every new note automatically (on this server, nothing leaves it)
          </label>
          <label className="check">
            Model
            <select value={settings.default_model} onChange={(event) => update({ default_model: event.target.value })}>
              {models.map((model) => (
                <option key={model} value={model}>
                  {model}
                </option>
              ))}
            </select>
            <span className="muted">bigger is more accurate and slower</span>
          </label>
          <div className="check">
            <button type="button" className="ghost" onClick={backfill}>
              Transcribe all notes without a transcript
            </button>
            {backfilled != null && <span className="muted">{backfilled} queued</span>}
          </div>
        </>
      )}
    </section>
  );
}

export default function SettingsView() {
  return (
    <>
      <TranscriptionSettings />
      <DevicesView />
    </>
  );
}
