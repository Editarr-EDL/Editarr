"""Sentence-classifier audio filters, sensitivity rules and their capabilities."""

from __future__ import annotations

import pytest

from scanner import api
from scanner.http import scan_catalog_api
from scanner.modeling.model_acquisition_manifest import artifact_ids_for_backend, manifest
from scanner.models import ScanCapabilities
from scanner.pipeline import audio, audio_sentence_filters
from scanner.pipeline.audio_classifiers import SentenceScore
from scanner.pipeline.audio_sentence_filters import sentence_filter_findings
from scanner.settings import capabilities
from scanner.settings.audio_sensitivity import (
    CLASSIFIER_FILTERS,
    SENSITIVITY_RULES,
    WORD_LIST_FILTERS,
    sentence_rule,
)
from scanner.settings.audio_sensitivity_capabilities import audio_sensitivity_payload


class _FakeClassifier:
    def __init__(self, scores: dict[str, tuple[float, bool]]):
        self.scores = scores

    def score(self, texts):
        return [SentenceScore(*self.scores.get(text, (0.0, True))) for text in texts]


def _segment(start: float, text: str) -> dict:
    return {"start_seconds": start, "end_seconds": start + 2.0, "text": text, "words": []}


def _run(filter_id, segments, classifiers, words=frozenset(), padding=0.0):
    return sentence_filter_findings(
        segments,
        filter_id,
        "video-1",
        padding=padding,
        classifier_loader=lambda filter_name: _FakeClassifier(classifiers.get(filter_name, {})),
        word_detector=lambda _name: lambda text: any(word in text.split() for word in words),
    )


def test_rule_flags_a_sentence_only_when_enough_members_agree():
    # Careful: enguard 2M@0.5, enguard 8M@0.3, CobuildX@0.3, better-profanity, alt-check; 2 votes.
    segments = [_segment(0.0, "one vote"), _segment(5.0, "two votes"), _segment(9.0, "below")]
    classifiers = {
        "enguard_tiny_2m": {"one vote": (0.9, True), "two votes": (0.6, True),
                            "below": (0.49, True)},
        "enguard_tiny_8m": {"two votes": (0.3, True), "below": (0.29, True)},
    }

    findings = _run("sensitivity_careful", segments, classifiers, padding=0.5)

    assert [(item.details, item.start_seconds, item.end_seconds) for item in findings] == [
        ("two votes", 4.5, 7.5)
    ]
    assert findings[0].subcategory.value == "sexualDialogue"
    assert findings[0].label == "sexual reference"
    assert findings[0].source == "audio"
    assert findings[0].confidence == 0.6


def test_word_list_votes_label_the_finding_with_the_profane_word():
    segments = [_segment(0.0, "Well darn it."), _segment(4.0, "that is darn rude")]
    classifiers = {"cbx_profanity_17m": {"that is darn rude": (0.9, False)}}

    findings = _run("sensitivity_balanced", segments, classifiers, words={"darn"})

    assert [(item.label, item.subcategory.value, item.confidence) for item in findings] == [
        ("darn", "swearing", 0.9),
        ("darn", "swearing", 0.9),
    ]


def test_cobuildx_flags_without_a_sexual_head_are_vulgarity():
    segments = [_segment(0.0, "you absolute pig"), _segment(4.0, "nice weather")]
    classifiers = {"cbx_profanity_17m": {"you absolute pig": (0.85, False),
                                         "nice weather": (0.79, True)}}

    findings = _run("cbx_profanity_17m", segments, classifiers)

    # A single classifier filter uses its own threshold (0.8 for CobuildX).
    assert [(item.details, item.label, item.subcategory.value) for item in findings] == [
        ("you absolute pig", "offensive language", "vulgarity")
    ]


def test_scan_audio_runs_a_rule_and_keeps_deny_word_findings(monkeypatch):
    segments = [_segment(0.0, "I want you in my bed"), _segment(5.0, "pass the banana")]
    monkeypatch.setattr(audio, "_transcription_with_cache", lambda *_args, **_kwargs: segments)
    loaded = []

    def load(filter_id):
        loaded.append(filter_id)
        return _FakeClassifier({"I want you in my bed": (0.95, True)})

    monkeypatch.setattr(audio_sentence_filters, "load_classifier", load)
    monkeypatch.setattr(
        audio_sentence_filters, "_default_word_detector", lambda _name: lambda _text: False
    )

    findings = audio.scan_audio(
        "example.wav", "scan-1", "whisper", "sensitivity_balanced", deny_words=["banana"],
        audio_padding_seconds=0.0,
    )

    assert sorted((item.label, item.details) for item in findings) == [
        ("banana", "pass the banana"),
        ("sexual reference", "I want you in my bed"),
    ]
    assert loaded == ["enguard_tiny_2m", "enguard_tiny_8m", "cbx_profanity_17m"]


def test_manifest_owns_every_rule_member_artifact():
    declared = manifest()
    for rule in SENSITIVITY_RULES:
        members = rule.member_filters()
        expected = {
            CLASSIFIER_FILTERS[member].artifact_id
            for member in members
            if member in CLASSIFIER_FILTERS
        }
        assert set(artifact_ids_for_backend(rule.id)) == expected
        for member in members:
            if member in WORD_LIST_FILTERS:
                package = declared.artifact(f"{member.replace('_', '-')}-package-data")
                assert rule.id in package.backend_ids
    for classifier in CLASSIFIER_FILTERS.values():
        artifact = declared.artifact(classifier.artifact_id)
        assert artifact_ids_for_backend(classifier.id) == (artifact.id,)
        assert artifact.backend_ids[0] == classifier.id
        assert all(not item.path.endswith(".py") for item in artifact.files)
        assert all(item.sha256 for item in artifact.files if item.path == "model.safetensors")


def _environment(packages: set[str]) -> capabilities.CapabilityEnvironment:
    return capabilities.CapabilityEnvironment(
        system="Darwin",
        machine="arm64",
        package_available=packages.__contains__,
        providers=frozenset({"CPUExecutionProvider"}),
        torch_devices=frozenset({"mps"}),
    )


_ALL_PACKAGES = {
    "better_profanity", "glin_profanity", "profanity_check", "torch", "transformers",
    "safetensors", "model2vec", "skops",
}


def test_rules_are_unavailable_when_a_member_is():
    declared = {item.id: item for item in capabilities.model_capabilities(
        _environment(_ALL_PACKAGES - {"glin_profanity"}))}

    assert declared["enguard_tiny_2m"].device == "cpu"
    assert declared["uget_sexual_content"].device == "metal"
    unavailable = {
        rule.id for rule in SENSITIVITY_RULES if "glin_profanity" in rule.member_filters()
    }
    for rule in SENSITIVITY_RULES:
        capability = declared[rule.id]
        if rule.id in unavailable:
            assert capability.availability == "unavailable"
            assert capability.reason == "missing_package"
        else:
            assert capability.availability == "available"
    rules = audio_sensitivity_payload(declared.values())["rules"]
    assert {rule["id"] for rule in rules if not rule["available"]} == unavailable

    without_model2vec = capabilities.model_capabilities(_environment(_ALL_PACKAGES - {"skops"}))
    by_id = {item.id: item.availability for item in without_model2vec}
    assert by_id["enguard_tiny_8m"] == "unavailable"
    assert by_id["cbx_profanity_17m"] == "available"
    assert all(by_id[rule.id] == "unavailable" for rule in SENSITIVITY_RULES)


def test_capabilities_publish_rules_estimates_and_selectable_ids(monkeypatch):
    monkeypatch.setattr(
        scan_catalog_api, "current_environment", lambda: _environment(_ALL_PACKAGES)
    )

    payload = ScanCapabilities.model_validate(api.api_capabilities())

    selectable = [item.id for item in payload.audio_filters]
    assert {"enguard_tiny_2m", "cbx_profanity_17m", "sensitivity_balanced"} <= set(selectable)
    assert payload.audio_filter_estimates["better_profanity"].recall == 0.843
    assert payload.audio_filter_estimates["qwen"].sample == "partial"
    assert payload.audio_sensitivity.default == "sensitivity_balanced"
    rules = payload.audio_sensitivity.rules
    assert [rule.name for rule in rules] == [
        "Precise", "Careful", "Balanced", "Thorough", "Very thorough", "Maximum",
    ]
    precise = rules[0]
    assert precise.min_votes == 3 and precise.available
    assert precise.members[0].model_dump() == {"filter": "enguard_tiny_2m", "threshold": 0.7}
    assert precise.members[4].model_dump() == {"filter": "better_profanity", "threshold": None}
    assert precise.estimate.false_flags_per_hour == 12.3
    # 38.4 false flags per hour at 60.1% precision is about 96 findings an hour.
    assert rules[2].estimate.findings_per_hour == 96.2
    assert all(rule.blasphemy for rule in rules)
    blasphemy = payload.audio_sensitivity.blasphemy
    assert blasphemy.rules_and_qwen.recall > blasphemy.rules.recall
    times = payload.audio_scan_time_estimates
    transcription = times.transcriber_seconds_per_audio_hour
    assert transcription["whisper"] > transcription["apple_speech"]
    assert times.qwen_categorization_seconds_per_finding > 0


@pytest.mark.parametrize("audio_filter", ["sensitivity_balanced", "uget_sexual_content"])
def test_scan_options_accept_sentence_filters(monkeypatch, audio_filter):
    checked = []
    monkeypatch.setattr(api, "require_available", checked.append)

    options = api.ScanOptions(scan_video=False, audio_filter=audio_filter)

    assert options.audio_filter == audio_filter
    assert audio_filter in checked


def test_single_classifier_rule_uses_the_filter_threshold():
    rule = sentence_rule("enguard_small_32m")
    assert (rule.min_votes, rule.members[0].threshold) == (1, 0.4)
    assert sentence_rule("better_profanity") is None


class _KeywordClassifier:
    """Scores 0.95 when any keyword is present, else 0.05."""

    def __init__(self, *keywords: str):
        self.keywords = keywords

    def score(self, texts):
        return [SentenceScore(0.95 if any(key in text.casefold() for key in self.keywords)
                              else 0.05) for text in texts]


def _timed_segment(start: float, text: str) -> dict:
    words = [{"word": word, "start_seconds": start + index, "end_seconds": start + index + 0.5}
             for index, word in enumerate(text.split())]
    return {"start_seconds": start, "end_seconds": start + len(words), "text": text,
            "words": words}


def _run_with(filter_id, segments, classifier, words=frozenset(), padding=0.0):
    return sentence_filter_findings(
        segments, filter_id, "video-1", padding=padding,
        classifier_loader=lambda _name: classifier,
        word_detector=lambda _name: lambda text: any(word in text.split() for word in words),
    )


def test_flags_narrow_to_the_word_list_match_and_the_occluded_word():
    segments = [_timed_segment(10.0, "well darn it now"),
                _timed_segment(20.0, "he can get an erection tonight")]

    findings = _run_with("sensitivity_balanced", segments, _KeywordClassifier("erection"),
                         words={"darn"}, padding=0.25)

    assert [(item.label, item.start_seconds, item.end_seconds, item.details)
            for item in findings] == [
        ("darn", 10.75, 11.75, "well darn it now"),
        ("erection", 23.75, 24.75, "he can get an erection tonight"),
    ]
    assert findings[1].subcategory.value == "sexualDialogue"


def test_spread_out_meaning_keeps_the_whole_sentence():
    # Removing either word alone still leaves the sentence flagged, and no 1-3 word window
    # covers both, so the whole unit stays flagged.
    segments = [_timed_segment(0.0, "lick the sticky jelly off her finger")]

    findings = _run_with("enguard_tiny_2m", segments, _KeywordClassifier("lick", "finger"))

    assert [(item.start_seconds, item.end_seconds) for item in findings] == [(0.0, 7.0)]


def test_a_span_is_kept_only_when_removing_it_clears_every_vote():
    # Balanced is any of four. The Model2Vec voters point at "sexy"; CobuildX, which only
    # verifies here, still flags "pig", so muting "sexy" alone would not clear the line.
    segments = [_timed_segment(0.0, "you sexy pig over there"),
                _timed_segment(10.0, "you sexy thing over there")]
    classifiers = {"enguard_tiny_2m": _KeywordClassifier("sexy"),
                   "enguard_tiny_8m": _KeywordClassifier("sexy"),
                   "cbx_profanity_17m": _KeywordClassifier("pig")}

    findings = sentence_filter_findings(
        segments, "sensitivity_balanced", "video-1", padding=0.0,
        classifier_loader=classifiers.__getitem__,
        word_detector=lambda _name: lambda _text: False,
    )

    assert [(item.start_seconds, item.end_seconds) for item in findings] == [
        (0.0, 5.0), (11.0, 11.5)
    ]


def test_cohere_scan_time_follows_the_device_it_will_run_on():
    from types import SimpleNamespace

    from scanner.settings.audio_sensitivity_estimates import scan_time_estimates

    def rates(device):
        capabilities = [SimpleNamespace(id=backend, device=device)
                        for backend in ("cohere_transcribe", "cohere_transcribe_nano")]
        return scan_time_estimates(capabilities)["transcriber_seconds_per_audio_hour"]

    assert rates("metal")["cohere_transcribe"] == 140
    assert rates("cpu")["cohere_transcribe"] == 1320
    assert rates("cpu")["cohere_transcribe_nano"] == 330
    assert rates("cpu")["whisper"] == 340
