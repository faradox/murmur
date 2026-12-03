import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../shared/api.js";
import NoteCard from "./NoteCard.jsx";
import Player from "./Player.jsx";
import TranscriptCard from "./TranscriptCard.jsx";

const POLL_MS = 3000;

function jobLabel(job, languages) {
  const { model, language } = job.payload;
  const what = `${model}${language ? `, ${languages[language] || language}` : ""}`;
  if (job.status === "queued") return `Waiting to transcribe (${what})${job.last_error ? ": retrying" : ""}`;
  if (job.status === "running") return `Transcribing (${what})...`;
  return `Transcription failed (${what}): ${job.last_error}`;
}

// Spec 5 "Detail": the note, a player, its transcripts, and the Transcribe form.
export default function DetailView({ id, tags, onTagsChanged, onBack }) {
  const [capture, setCapture] = useState(null);
  const [transcripts, setTranscripts] = useState([]);
  const [jobs, setJobs] = useState([]);
  const [engines, setEngines] = useState(null);
  const [options, setOptions] = useState({ model: "", language: "" });
  const [error, setError] = useState(null);
  const playerRef = useRef(null);

  const load = useCallback(async () => {
    try {
      const [c, t, j] = await Promise.all([api.getCapture(id), api.listTranscripts(id), api.listJobs(id)]);
      setCapture(c);
      setTranscripts(t.transcripts);
      setJobs(j.jobs);
    } catch (e) {
      setError(e.message);
    }
  }, [id]);

  useEffect(() => {
    load();
    api.engines().then(
      (res) => {
        setEngines(res);
        setOptions((current) => ({ ...current, model: res.engines[0].default_model }));
      },
      () => {},
    );
  }, [load]);

  const active = jobs.some((job) => job.status === "queued" || job.status === "running");
  useEffect(() => {
    if (!active) return undefined;
    const timer = setInterval(load, POLL_MS);
    return () => clearInterval(timer);
  }, [active, load]);

  const transcribe = async () => {
    setError(null);
    try {
      await api.transcribe(id, { model: options.model, language: options.language || null });
      load();
    } catch (e) {
      setError(e.message);
    }
  };

  if (!capture) {
    return <section>{error ? <p className="error">{error}</p> : <p className="muted">Loading...</p>}</section>;
  }

  const languages = engines?.languages || {};
  // Failed jobs older than the newest transcript are history, not news.
  const newest = transcripts[0]?.created_at || "";
  const visibleJobs = jobs.filter(
    (job) => job.status !== "done" && (job.status !== "failed" || job.updated_at > newest),
  );

  return (
    <section className="detail">
      <button type="button" className="link back" onClick={onBack}>
        ← Back
      </button>

      <ul className="notes">
        <NoteCard
          key={capture.updated_at}
          capture={capture}
          mode="notes"
          tags={tags}
          hideAudio
          onUpdated={(updated) => {
            setCapture(updated);
            onTagsChanged();
          }}
          onRemoved={onBack}
        />
      </ul>

      {capture.audio ? (
        <Player ref={playerRef} src={api.audioUrl(capture.id)} />
      ) : (
        <p className="pending">Audio still uploading from the phone</p>
      )}

      <div className="section-head transcripts-head">
        <h2>Transcripts</h2>
      </div>

      {capture.audio && engines && (
        <div className="transcribe-form">
          <select value={options.model} onChange={(e) => setOptions({ ...options, model: e.target.value })}>
            {engines.engines[0].models.map((model) => (
              <option key={model} value={model}>
                {model}
              </option>
            ))}
          </select>
          <select value={options.language} onChange={(e) => setOptions({ ...options, language: e.target.value })}>
            <option value="">Language: from tags, else detect ({engines.detect_languages.join("/")})</option>
            {Object.entries(languages).map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </select>
          <button type="button" className="primary" onClick={transcribe}>
            Transcribe
          </button>
        </div>
      )}

      {error && <p className="error">{error}</p>}
      {visibleJobs.map((job) => (
        <p key={job.id} className={job.status === "failed" ? "error" : "job-line"}>
          {jobLabel(job, languages)}
        </p>
      ))}
      {transcripts.length === 0 && visibleJobs.length === 0 && <p className="empty">No transcript yet.</p>}

      {transcripts.map((transcript) => (
        <TranscriptCard
          key={`${transcript.id}-${transcript.preferred}-${transcript.edited_text}`}
          transcript={transcript}
          languages={languages}
          onChanged={load}
          onSeek={(time) => {
            const audio = playerRef.current;
            if (!audio) return;
            audio.currentTime = time;
            audio.play();
          }}
        />
      ))}
    </section>
  );
}
