"""Cohere Transcribe 2 backend: model loading, word timing, segmentation and caching."""

import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from scanner.pipeline import audio, cohere_transcribe
from scanner.runtime import subtitle_transcript


def _write_wav(path: Path, seconds: float = 1.0) -> None:
    with wave.open(str(path), "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(16_000)
        target.writeframes(np.full(int(16_000 * seconds), 16384, dtype="<i2").tobytes())


def test_scan_audio_times_cohere_words_on_the_managed_checkpoint(monkeypatch, tmp_path):
    cohere_transcribe._loaded.clear()
    audio._audio_filter_detectors.clear()
    calls: dict = {}

    class Inputs(dict):
        def to(self, device, dtype):
            calls["inputs_to"] = (device, dtype)
            return self

    class Processor:
        def apply_transcription_request(self, samples, **kwargs):
            calls["samples"], calls["request"] = samples, kwargs
            return Inputs(attention_mask="mask", audio_chunk_index=[(0, 0), (0, 1)])

        def decode(self, sequences, **kwargs):
            return ["Hello, darn it.", "Bye."]

        def align_word_timestamps(self, texts, logits, mask, **kwargs):
            calls["align"] = (texts, logits, mask, kwargs)
            words = [("Hello,", 0.5, 0.9), ("darn", 1.0, 1.3), ("it.", 1.3, 1.5),
                     ("Bye.", 40.0, 40.4)]
            return [{"chunks": [{"text": w, "timestamp": (s, e)} for w, s, e in words]}]

    class Model:
        device, dtype = "cpu", "bf16"

        def eval(self):
            return self

        def to(self, device):
            calls["device"] = device
            return self

        def generate(self, **kwargs):
            calls["generate"] = kwargs
            return SimpleNamespace(sequences="ids", alignment_logits="logits")

    def from_pretrained(kind):
        def load(path, **kwargs):
            calls.setdefault("loaded", []).append((kind, path, kwargs))
            return Processor() if kind == "processor" else Model()
        return load

    monkeypatch.setitem(sys.modules, "transformers", SimpleNamespace(
        AutoProcessor=SimpleNamespace(from_pretrained=from_pretrained("processor")),
        AutoModelForSpeechSeq2Seq=SimpleNamespace(from_pretrained=from_pretrained("model")),
    ))
    monkeypatch.setattr(audio, "acquire_backend", lambda backend: {
        "cohere-transcribe-2-0-nano": Path(f"/managed/{backend}"),
    })
    monkeypatch.setattr(cohere_transcribe, "current_environment",
                        lambda: SimpleNamespace(torch_device="metal"))
    monkeypatch.setattr(audio.profanity, "contains_profanity", lambda word: word == "darn")
    wav = tmp_path / "audio.wav"
    _write_wav(wav)

    findings = audio.scan_audio(str(wav), "scan-1", "cohere-transcribe-nano",
                                audio_padding_seconds=0.0)

    assert [(f.label, f.start_seconds, f.end_seconds, f.details) for f in findings] == [
        ("darn", 1.0, 1.3, "Hello, darn it."),
    ]
    assert [path for _kind, path, _ in calls["loaded"]] == ["/managed/cohere_transcribe_nano"] * 2
    assert calls["loaded"][1][2] == {"dtype": "auto"}
    assert calls["device"] == "mps"
    assert calls["request"] == {"language": None, "transcript_mode": "verbatim"}
    assert calls["samples"].dtype == np.float32 and calls["samples"][0] == pytest.approx(0.5)
    assert calls["generate"]["return_alignment_logits"] is True
    assert calls["align"] == (["Hello, darn it.", "Bye."], "logits", "mask",
                              {"language": None, "audio_chunk_index": [(0, 0), (0, 1)]})


def test_aligned_words_group_into_sentences_pauses_and_bounded_spans():
    def words(*items):
        return [{"text": text, "timestamp": (start, end)} for text, start, end in items]

    segments = cohere_transcribe.group_words(words(
        ("Run!", 0.0, 0.3), ("Dr.", 0.35, 0.38), ("Now", 0.4, 0.6),
        ("wait", 2.0, 2.2), ("“Go.”", 2.3, 2.5),
        ("你", 3.0, 3.1), ("好", 3.1, 3.2), ("lost", None, None),
        *((f"w{index}", 5.0 + index, 5.5 + index) for index in range(20)),
    ))

    texts = [segment["text"] for segment in segments]
    assert texts[:4] == ["Run!", "Dr. Now", "wait “Go.”", "你好"]
    assert segments[2]["start"] == 2.0 and segments[2]["end"] == 2.5
    assert all(segment["end"] - segment["start"] <= 15.0 for segment in segments)
    assert sum(len(segment["words"]) for segment in segments) == 27


def test_cohere_transcripts_have_their_own_cache_keys_and_variants(monkeypatch, tmp_path):
    assert audio.transcription_cache_model_key("cohere_transcribe") == "cohere_transcribe_v2"
    assert audio.transcription_cache_model_key("cohere_transcribe_nano") == (
        "cohere_transcribe_nano_v2"
    )
    for name in ("cohere_transcribe_v1", "cohere_transcribe_nano_v2"):
        (tmp_path / f"transcript_{name}.json").write_text("[]")
    monkeypatch.setattr(subtitle_transcript, "transcription_cache_path",
                        lambda _id, key, create: tmp_path / f"transcript_{key}.json")
    reviewed = SimpleNamespace(transcripts=["cohere_transcribe"], source=SimpleNamespace(id="v"))

    names = [path.name for path in subtitle_transcript._cache_paths(reviewed)]

    assert names == ["transcript_cohere_transcribe_v2.json", "transcript_cohere_transcribe_v1.json"]


def test_korean_words_keep_their_spaces_while_chinese_joins_without_them():
    def words(*items):
        return [{"text": text, "timestamp": (start, start + 0.2)} for text, start in items]

    korean, chinese = cohere_transcribe.group_words(words(
        ("안녕하세요", 0.0), ("저는", 0.3), ("학생입니다.", 0.6), ("你", 3.0), ("好", 3.3),
    ))

    assert korean["text"] == "안녕하세요 저는 학생입니다."
    assert chinese["text"] == "你好"
