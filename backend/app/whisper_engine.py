"""local-whisper (spec 8.2): faster-whisper on the server CPU, int8. Imported by
the worker only; the API image does not install faster-whisper."""

import gc
import logging
from typing import BinaryIO

import av
import numpy as np
from faster_whisper import WhisperModel

from app.transcription import EngineResult

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000


def decode_audio(audio: BinaryIO) -> np.ndarray:
    """16 kHz mono float32 samples, decoded in memory (no temp file). Our own
    version: faster-whisper 1.2.1's passes an option newer PyAV releases reject."""
    resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
    chunks = []
    with av.open(audio, mode="r") as container:
        for frame in container.decode(audio=0):
            chunks.extend(f.to_ndarray().reshape(-1) for f in resampler.resample(frame))
        chunks.extend(f.to_ndarray().reshape(-1) for f in resampler.resample(None))
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32) / 32768.0


class LocalWhisper:
    def __init__(self, models_dir: str, threads: int):
        self.models_dir = models_dir
        self.threads = threads
        # One model in memory at a time; switching models frees the old one.
        self._loaded: tuple[str, WhisperModel] | None = None

    def _model(self, name: str) -> WhisperModel:
        if self._loaded is None or self._loaded[0] != name:
            self.unload()
            log.info("Loading Whisper model %s (downloaded once into %s)", name, self.models_dir)
            model = WhisperModel(
                name,
                device="cpu",
                compute_type="int8",
                cpu_threads=self.threads,
                download_root=self.models_dir,
            )
            self._loaded = (name, model)
        return self._loaded[1]

    def unload(self) -> None:
        """Frees the model's memory; the next job loads it again (a few seconds)."""
        if self._loaded is not None:
            log.info("Unloading Whisper model %s", self._loaded[0])
            self._loaded = None
            gc.collect()

    def transcribe(
        self, audio: BinaryIO, model: str, language: str | None, detect_languages: tuple[str, ...]
    ) -> EngineResult:
        samples = decode_audio(audio)
        whisper = self._model(model)
        if language is None and detect_languages:
            language = self._detect(whisper, samples, detect_languages)
        segments, info = whisper.transcribe(samples, language=language, vad_filter=True, beam_size=5)
        parts = [
            {"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip()}
            for s in segments
        ]
        text = " ".join(p["text"] for p in parts if p["text"]).strip()
        return EngineResult(text=text, language=info.language, segments=parts)

    @staticmethod
    def _detect(whisper: WhisperModel, samples, allowed: tuple[str, ...]) -> str | None:
        """Best of the allowed languages (spec 8.3): unrestricted detection on short
        clips picks languages nobody spoke."""
        try:
            _, _, probabilities = whisper.detect_language(samples, vad_filter=True)
        except (AttributeError, TypeError, ValueError) as exc:
            log.warning("Language detection unavailable (%s); letting Whisper decide", exc)
            return None
        candidates = [(lang, p) for lang, p in probabilities if lang in allowed]
        return max(candidates, key=lambda item: item[1])[0] if candidates else None
