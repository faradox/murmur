import { forwardRef, useEffect, useState } from "react";

const SPEEDS = [1, 1.25, 1.5, 2];

function typing(target) {
  return ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) || target.isContentEditable;
}

// The detail view's player: speed buttons and keyboard control (space plays
// and pauses, arrows jump 5 s) while no text field has the focus.
const Player = forwardRef(function Player({ src }, ref) {
  const [speed, setSpeed] = useState(1);

  useEffect(() => {
    const onKey = (event) => {
      const audio = ref.current;
      if (!audio || typing(event.target) || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === " ") {
        event.preventDefault();
        if (audio.paused) audio.play();
        else audio.pause();
      } else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
        event.preventDefault();
        audio.currentTime = Math.max(0, audio.currentTime + (event.key === "ArrowLeft" ? -5 : 5));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [ref]);

  const changeSpeed = (value) => {
    setSpeed(value);
    if (ref.current) ref.current.playbackRate = value;
  };

  return (
    <div className="player">
      <audio ref={ref} controls preload="metadata" src={src} onPlay={(e) => (e.target.playbackRate = speed)} />
      <div className="speeds">
        {SPEEDS.map((value) => (
          <button
            key={value}
            type="button"
            className={`ghost small${value === speed ? " active" : ""}`}
            onClick={() => changeSpeed(value)}
          >
            {value}×
          </button>
        ))}
        <span className="muted keys">Space play/pause · ← → 5 s</span>
      </div>
    </div>
  );
});

export default Player;
