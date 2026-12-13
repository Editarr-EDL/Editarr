"""Blasphemy detection in sensitivity-rule audio scans: the NO BLASPHEMY port and Qwen check."""

from __future__ import annotations

import json
import re

import pytest

from scanner.models import FindingCreate, McfCategory
from scanner.pipeline import audio, audio_sentence_filters
from scanner.pipeline.audio_blasphemy import (
    blasphemy_findings,
    rule_blasphemy_findings,
    without_deity_profanity,
)
from scanner.pipeline.audio_classifiers import SentenceScore
from scanner.pipeline.blasphemy_rules import GENERAL, find_matches, fingerprint
from scanner.pipeline.qwen_blasphemy import QwenBlasphemyResult, detect_blasphemy, parse_matches
from scanner.settings.audio_sensitivity import SENSITIVITY_RULES, sentence_filter_settings


def _segment(start: float, text: str) -> dict:
    words = [{"word": f" {word}", "start_seconds": start + index,
              "end_seconds": start + index + 0.5} for index, word in enumerate(text.split())]
    return {"start_seconds": start, "end_seconds": start + len(words), "text": text,
            "words": words}


def test_port_keeps_the_upstream_fingerprints():
    assert fingerprint("God") == fingerprint("ＧＯＤ") == GENERAL


@pytest.mark.parametrize(("text", "expected"), [
    ("Oh my God, this is amazing", ["Oh my God"]),
    ("Jesus! What happened?", ["Jesus"]),
    ("Goddamn it", ["Goddamn"]),
    ("For God's sake, stop", ["For God's sake"]),
    ("Holy sh*t!", ["Holy sh*t"]),
    ("Jesus H. Christ!", ["Jesus H. Christ"]),
    ("Lord, have mercy on us", []),
    ("Oh God, please help me", []),
    ("God is good", []),
    ("We pray to God every night", []),
    ("I believe in God", []),
    ("Jesus said love your neighbor", []),
])
def test_rules_flag_irreverent_uses_but_not_prayer(text, expected):
    assert [text[start:end] for start, end in find_matches(text)] == expected


def test_rule_findings_cover_only_the_deity_words():
    findings = rule_blasphemy_findings(
        [_segment(10.0, "Well, oh my God, look at that"), _segment(20.0, "Jesus H. Christ!")],
        "video-1", padding=0.25)

    assert [(item.label, item.subcategory, item.start_seconds, item.end_seconds)
            for item in findings] == [
        ("god", McfCategory.blasphemy, 12.75, 13.75),
        ("jesus h christ", McfCategory.blasphemy, 19.75, 22.75),
    ]


def test_deity_profanity_is_left_to_the_blasphemy_detectors():
    def finding(label, subcategory):
        return FindingCreate(video_id="v", source="audio", category="language",
                             subcategory=subcategory, severity="medium", confidence=0.9,
                             start_seconds=0.0, end_seconds=1.0, label=label)

    kept = without_deity_profanity([
        finding("god", "swearing"), finding("goddamn", "swearing"),
        finding("oh my god", "swearing"), finding("thank god", "swearing"),
        finding("god damn it", "swearing"), finding("holy shit", "vulgarity"),
        finding("fuck", "swearing"), finding("god", "blasphemy"),
    ])
    # Profanity beside the deity word stays: blasphemy findings now cover only "god"/"holy".
    assert [item.label for item in kept] == ["god damn it", "holy shit", "fuck", "god"]


def test_qwen_check_guards_phrases_and_retries_invalid_batches():
    segments = [_segment(0.0, "Jesus, you scared me"), _segment(5.0, "this is damn good"),
                _segment(9.0, "Christ almighty")]
    calls = []

    def generate(prompt, max_tokens):
        lines = [line["text"] for line in json.loads(prompt.rsplit("Lines: ", 1)[1])]
        calls.append(len(lines))
        if len(lines) == 3 or any("Christ" in line for line in lines):
            return "not json"
        return json.dumps({"matches": [
            {"id": index, "phrase": "Jesus" if "Jesus" in line else "damn"}
            for index, line in enumerate(lines)]})

    result = detect_blasphemy(segments, generate, "video-1", padding=0.0)

    # The batch of three fails and is split; "Christ almighty" fails alone and is skipped.
    assert calls == [3, 1, 2, 1, 1]
    assert result.invalid_lines == 1
    # "damn" has no deity word, so the guard drops it.
    assert [(item.label, item.start_seconds, item.end_seconds) for item in result.findings] == [
        ("jesus", 0.0, 0.5)]


def test_qwen_findings_cover_only_the_deity_word_of_a_whole_line_phrase():
    segments = [_segment(880.0, "Lord, you must forgive my fellow countrymen.")]

    def generate(prompt, max_tokens):
        return json.dumps({"matches": [
            {"id": 0, "phrase": "Lord, you must forgive my fellow countrymen."}]})

    result = detect_blasphemy(segments, generate, "video-1", padding=0.0)

    assert [(item.label, item.start_seconds, item.end_seconds)
            for item in result.findings] == [("lord", 880.0, 880.5)]


def test_qwen_phrases_on_a_misnumbered_line_are_found_nearby_or_dropped():
    segments = [_segment(0.0, "Coach, lasso."),
                _segment(5.0, "Lord, you must forgive my fellow countrymen."),
                _segment(15.0, "Nice to meet you.")]

    def generate(prompt, max_tokens):
        return json.dumps({"matches": [
            {"id": 0, "phrase": "Lord, you must forgive my fellow countrymen"},
            {"id": 2, "phrase": "oh my god"}]})

    result = detect_blasphemy(segments, generate, "video-1", padding=0.0)

    # Qwen numbered line 0, but the phrase is on line 1; "oh my god" is on no line.
    assert [(item.label, item.start_seconds, item.details)
            for item in result.findings] == [
        ("lord", 5.0, "Lord, you must forgive my fellow countrymen.")]


def test_qwen_response_parsing():
    assert parse_matches('```json\n{"matches": [{"id": 1, "phrase": "God"}]}\n```', 2) == {
        1: "God"}
    assert parse_matches('{"matches": [{"id": 2, "phrase": "God"}]}', 2) is None
    assert parse_matches("not json", 2) is None


def test_qwen_findings_add_what_the_rules_missed():
    segments = [_segment(0.0, "Oh my God, look"), _segment(10.0, "Jesus what happened")]

    def qwen(segments, model, video_id, **_kwargs):
        def found(start, end, label):
            return FindingCreate(video_id=video_id, source="audio", category="language",
                                 subcategory="blasphemy", severity="medium", confidence=0.9,
                                 start_seconds=start, end_seconds=end, label=label)
        return QwenBlasphemyResult([found(1.0, 2.5, "my god"), found(10.0, 10.5, "jesus")])

    findings, outcome = blasphemy_findings(segments, "video-1", padding=0.0,
                                           qwen_model="qwen", qwen_check=qwen)
    assert outcome == "complete"
    assert [item.label for item in findings] == ["god", "jesus"]
    assert blasphemy_findings(segments, "video-1", padding=0.0, qwen_model=None)[1] == (
        "not_requested")


def test_every_sensitivity_rule_detects_blasphemy():
    assert all(rule.blasphemy for rule in SENSITIVITY_RULES)
    assert "blasphemy" in sentence_filter_settings("sensitivity_balanced")
    assert "blasphemy" not in sentence_filter_settings("enguard_tiny_2m")


class _Quiet:
    def score(self, texts):
        return [SentenceScore(0.0) for _ in texts]


def test_rule_scans_flag_blasphemy_but_not_sincere_mentions(monkeypatch):
    segments = [_segment(0.0, "I believe in God"), _segment(10.0, "Oh my God, no")]
    monkeypatch.setattr(audio, "_transcription_with_cache", lambda *_args, **_kwargs: segments)
    monkeypatch.setattr(audio_sentence_filters, "load_classifier", lambda _name: _Quiet())
    # A word list that, like better-profanity, flags "god" on its own.
    monkeypatch.setattr(audio_sentence_filters, "_default_word_detector",
                        lambda _name: lambda text: "god" in text.casefold().split())

    findings = audio.scan_audio("example.wav", "scan-1", "whisper", "sensitivity_balanced",
                                audio_padding_seconds=0.0)

    assert [(item.label, item.subcategory.value) for item in findings] == [
        ("god", "blasphemy")]


def test_rule_scans_keep_profanity_beside_a_deity_word(monkeypatch):
    segments = [_segment(0.0, "God, shit!")]
    monkeypatch.setattr(audio, "_transcription_with_cache", lambda *_args, **_kwargs: segments)
    monkeypatch.setattr(audio_sentence_filters, "load_classifier", lambda _name: _Quiet())
    flagged = {"god", "shit"}
    monkeypatch.setattr(
        audio_sentence_filters, "_default_word_detector",
        lambda _name: lambda text: bool(flagged & set(re.findall(r"[a-z]+", text.casefold()))),
    )

    findings = audio.scan_audio("example.wav", "scan-1", "whisper", "sensitivity_balanced",
                                audio_padding_seconds=0.0)

    assert ("shit", 1.0, 1.5) in [
        (item.label, item.start_seconds, item.end_seconds) for item in findings
        if item.subcategory != McfCategory.blasphemy
    ]


def test_untimed_profanity_beside_a_deity_word_keeps_its_unit(monkeypatch):
    segments = [{"start_seconds": 0.0, "end_seconds": 2.0, "text": "God, shit!", "words": []}]
    monkeypatch.setattr(audio, "_transcription_with_cache", lambda *_args, **_kwargs: segments)
    monkeypatch.setattr(audio_sentence_filters, "load_classifier", lambda _name: _Quiet())
    flagged = {"god", "shit"}
    monkeypatch.setattr(
        audio_sentence_filters, "_default_word_detector",
        lambda _name: lambda text: bool(flagged & set(re.findall(r"[a-z]+", text.casefold()))),
    )

    findings = audio.scan_audio("example.wav", "scan-1", "whisper", "sensitivity_balanced",
                                audio_padding_seconds=0.0)

    assert ("shit", 0.0, 2.0) in [
        (item.label, item.start_seconds, item.end_seconds) for item in findings
        if item.subcategory != McfCategory.blasphemy
    ]
