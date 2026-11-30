"""Subtitle redaction applies one rule to every audio language filter, whatever its origin."""

import pytest

import scanner.api  # noqa: F401 - load the application before repository modules
from scanner.formats.subtitle_redaction import SubtitleMute
from scanner.modeling.model_review_filters import ReviewFilter
from scanner.persistence.repository.review_policy import PreparedReviewPolicy
from scanner.persistence.repository.review_subtitles import subtitle_mutes
from scanner.settings.filter_defaults import EnforcedFilterPolicy

ORIGINS = {
    "scan": {"source_scan_id": "scan-1", "source_finding_id": 1},
    "manual": {"source_scan_id": "scan-1"},
    "community": {"community_source_id": "source-1", "community_filter_id": "f_1"},
}


def language_filter(origin, **changes):
    values = {
        "source": "audio",
        "category": "language",
        "subcategory": "swearing",
        "mcf_channel": "audio",
        "label": "damn",
        "details": None,
        "group_key": None,
        "start_seconds": 10,
        "end_seconds": 12,
        "confidence": None,
        "edit_action": "mute",
        "selected": True,
    }
    return ReviewFilter(id="filter", **ORIGINS[origin], **{**values, **changes})


def mutes(*filters):
    policy = PreparedReviewPolicy(None, EnforcedFilterPolicy(0), filters, filters)
    return subtitle_mutes(policy, 120)


def test_review_padding_uses_the_same_interval_for_subtitle_redaction():
    audio = language_filter("scan")
    policy = PreparedReviewPolicy(
        None, EnforcedFilterPolicy(0), (audio,), (audio,),
        audio_padding_seconds=0.1, audio_padding_filter_ids=frozenset({audio.id}),
    )
    assert subtitle_mutes(policy, 120) == (SubtitleMute(9.9, 12.1, "damn"),)


def test_policy_required_padding_encloses_raw_timing_without_double_rounding():
    audio = language_filter("scan", start_seconds=0.1004, end_seconds=0.2006)
    policy = PreparedReviewPolicy(
        None, EnforcedFilterPolicy(0), (audio,), (audio,),
        required_ids=frozenset({audio.id}),
        audio_padding_seconds=0.1, audio_padding_filter_ids=frozenset({audio.id}),
    )
    (mute,) = subtitle_mutes(policy, 120)
    assert mute.start == pytest.approx(0.0004)
    assert mute.end == pytest.approx(0.3006)


@pytest.mark.parametrize("origin", sorted(ORIGINS))
@pytest.mark.parametrize("action", ["mute", "skip"])
def test_language_word_is_redacted_whatever_the_filter_action(origin, action):
    # A skip never leaves its word readable in a cue that is shown around the range.
    assert mutes(language_filter(origin, edit_action=action)) == (
        SubtitleMute(10.0, 12.0, "damn"),
    )


@pytest.mark.parametrize("origin", sorted(ORIGINS))
@pytest.mark.parametrize(
    "change",
    [
        {"selected": False},
        {"category": "violence", "subcategory": "violence"},
        {"mcf_channel": "video"},
        {"label": None},
    ],
)
def test_unselected_non_language_video_and_wordless_filters_redact_nothing(origin, change):
    assert mutes(language_filter(origin, edit_action="skip", **change)) == ()
