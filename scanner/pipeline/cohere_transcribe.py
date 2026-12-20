"""Cohere Transcribe 2 speech recognition with word timestamps through transformers."""

from __future__ import annotations

import re
import wave
from typing import Any

from scanner.settings.model_runtime import current_environment

BACKEND_ARTIFACTS = {
    "cohere_transcribe": "cohere-transcribe-2-0",
    "cohere_transcribe_nano": "cohere-transcribe-2-0-nano",
}
# Versions cached transcripts independently of the Whisper checkpoint setting.
TRANSCRIPT_REVISION = "v2"
SAMPLE_RATE = 16_000
_SENTENCE_END = re.compile(r"[.!?。！？…]['\"”’)\]]*$")
# Titles and abbreviations whose period does not end the sentence.
_ABBREVIATIONS = frozenset(
    "dr. mr. mrs. ms. mx. st. jr. sr. prof. capt. lt. col. gen. sgt. rev. vs. etc. no. mt.".split()
)
# Chinese and Japanese are written without spaces between words; Korean uses them.
_NO_SPACE_SCRIPT = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]")
_PAUSE_SECONDS = 1.0
_MAX_SEGMENT_SECONDS = 15.0

_loaded: dict[str, tuple[Any, Any]] = {}


def _load(backend_id: str) -> tuple[Any, Any]:
    """Acquire the pinned checkpoint once per process and place it on Metal or CPU."""
    if backend_id not in _loaded:
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

        from scanner.pipeline import audio as root

        path = str(root.acquire_backend(backend_id)[BACKEND_ARTIFACTS[backend_id]])
        device = "mps" if current_environment().torch_device == "metal" else "cpu"
        processor = AutoProcessor.from_pretrained(path)
        model = AutoModelForSpeechSeq2Seq.from_pretrained(path, dtype="auto")
        _loaded[backend_id] = (processor, model.eval().to(device))
    return _loaded[backend_id]


def _read_audio(audio_path: str) -> Any:
    """Return 16 kHz mono PCM as float32 samples, or the path for the processor to decode."""
    import numpy as np

    try:
        with wave.open(audio_path, "rb") as source:
            if (
                source.getcomptype() != "NONE"
                or source.getsampwidth() != 2
                or source.getframerate() != SAMPLE_RATE
            ):
                return audio_path
            channels = source.getnchannels()
            samples = np.frombuffer(source.readframes(source.getnframes()), dtype="<i2")
    except (OSError, wave.Error):
        return audio_path
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return samples.astype(np.float32) / 32768.0


def group_words(words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group aligned ``{"text", "timestamp"}`` words into sentence-sized timed segments.

    A segment ends at sentence punctuation, a pause of at least one second, or after
    15 seconds, so sentence filters and Qwen see units comparable to Whisper's.
    """
    segments: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []

    def flush() -> None:
        if not current:
            return
        separator = "" if all(_NO_SPACE_SCRIPT.search(word["word"]) for word in current) else " "
        segments.append(
            {
                "text": separator.join(word["word"] for word in current).strip(),
                "start": current[0]["start"],
                "end": current[-1]["end"],
                "words": list(current),
            }
        )
        current.clear()

    for item in words:
        start, end = item["timestamp"]
        if start is None or end is None:
            continue
        word = {"word": str(item["text"]), "start": float(start), "end": float(end)}
        if current and (
            word["start"] - current[-1]["end"] >= _PAUSE_SECONDS
            or word["end"] - current[0]["start"] > _MAX_SEGMENT_SECONDS
        ):
            flush()
        current.append(word)
        if _SENTENCE_END.search(word["word"]) and word["word"].lower() not in _ABBREVIATIONS:
            flush()
    flush()
    return segments


def transcribe(audio_path: str, backend_id: str) -> list[dict[str, Any]]:
    """Transcribe one file verbatim with automatic language detection and word timestamps.

    The processor splits audio longer than 35 seconds at quiet points; every chunk is
    decoded in one batch and its words are shifted back onto the file's timeline.
    """
    import torch

    processor, model = _load(backend_id)
    inputs = processor.apply_transcription_request(
        _read_audio(audio_path), language=None, transcript_mode="verbatim"
    ).to(model.device, dtype=model.dtype)
    with torch.inference_mode():
        outputs = model.generate(**inputs, return_alignment_logits=True)
    texts = processor.decode(outputs.sequences, skip_special_tokens=True)
    aligned = processor.align_word_timestamps(
        texts,
        outputs.alignment_logits,
        inputs["attention_mask"],
        language=None,
        audio_chunk_index=inputs.get("audio_chunk_index"),
    )
    return group_words(aligned[0]["chunks"]) if aligned else []
