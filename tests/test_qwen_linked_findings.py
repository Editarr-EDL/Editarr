"""Qwen classifications expand a general detector finding into linked specific findings."""

from pathlib import Path

from scanner.evaluation.qwen_classifications import QwenClassification
from scanner.models import FindingCreate, McfCategory, McfCategoryFamily, Severity
from scanner.pipeline.qwen_summary import QwenSummary
from scanner.pipeline.visual_summary import _FlaggedSegment, _summarized_findings

VIOLENCE = McfCategoryFamily.VIOLENCE
NUDITY = McfCategoryFamily.NUDITY


def _finding(family=VIOLENCE, subcategory="violence", label="d1_violence") -> FindingCreate:
    return FindingCreate(
        video_id="scan-1",
        category=family,
        subcategory=subcategory,
        start_seconds=4.0,
        end_seconds=5.0,
        severity=Severity.LOW,
        severity_source="confidence",
        confidence=0.8,
        label=label,
        source="visual",
    )


def _classification(family, subcategory, severity=None) -> QwenClassification:
    return QwenClassification(
        family=family,
        subcategory=McfCategory(subcategory),
        confidence=0.9,
        evidence="Visible evidence.",
        severity=severity,
    )


def _summarize(findings, *classifications, severities=None, valid=True):
    summary = QwenSummary(
        categories=tuple(item.subcategory.value for item in classifications) or ("violence",),
        explanation="A choke hold and a severed limb." if valid else "",
        valid_subcategorization_output=valid,
        severities=severities or {},
        classifications=classifications,
    )
    segment = _FlaggedSegment([(Path("frame.jpg"), 4.0)], findings, 6.0)
    return _summarized_findings(segment, summary)


def _shape(findings):
    return [
        (item.category.value, item.subcategory.value, item.severity, item.severity_source)
        for item in findings
    ]


def test_general_finding_expands_into_linked_specific_findings():
    gore, choking = _summarize(
        [_finding(), _finding(label="siglip")],
        _classification(VIOLENCE, "gore", 3),
        _classification(VIOLENCE, "choking", 2),
        severities={VIOLENCE: 3},
    )

    assert _shape([gore, choking]) == [
        ("violence", "gore", Severity.HIGH, "description_model"),
        ("violence", "choking", Severity.MEDIUM, "description_model"),
    ]
    assert gore.link_id and gore.link_id == choking.link_id
    for finding in (gore, choking):
        assert (finding.start_seconds, finding.end_seconds) == (4.0, 6.0)
        assert finding.confidence == 0.8
        assert finding.label == "d1_violence, siglip"
        assert finding.details == "A choke hold and a severed limb."
        assert finding.group_key == "gore|choking"
        assert finding.selected is True


def test_classification_without_a_level_uses_the_family_level():
    [finding] = _summarize(
        [_finding()], _classification(VIOLENCE, "gore"), severities={VIOLENCE: 2}
    )

    assert _shape([finding]) == [("violence", "gore", Severity.MEDIUM, "description_model")]
    assert finding.link_id is None


def test_single_classification_yields_one_unlinked_specific_finding():
    [finding] = _summarize([_finding()], _classification(VIOLENCE, "gore", 3))

    assert finding.subcategory == McfCategory("gore")
    assert finding.link_id is None


def test_specific_detector_finding_is_not_expanded():
    [finding] = _summarize(
        [_finding(NUDITY, "bareButtocks", "BUTTOCKS_EXPOSED")],
        _classification(NUDITY, "toplessness", 2),
        _classification(NUDITY, "nudity", 2),
        severities={NUDITY: 2},
    )

    assert _shape([finding]) == [("nudity", "bareButtocks", Severity.MEDIUM, "description_model")]
    assert finding.link_id is None


def test_invalid_reply_keeps_one_general_finding_without_a_link():
    [finding] = _summarize([_finding()], valid=False, severities={VIOLENCE: 1})

    assert _shape([finding]) == [("violence", "violence", Severity.LOW, "description_model")]
    assert finding.details is None
    assert finding.link_id is None


def test_every_finding_of_a_cross_family_clip_shares_one_link():
    findings = _summarize(
        [_finding(), _finding(NUDITY, "nudity", "nudenet")],
        _classification(VIOLENCE, "gore", 3),
        _classification(NUDITY, "toplessness", 2),
    )

    assert [(item.category.value, item.subcategory.value) for item in findings] == [
        ("violence", "gore"),
        ("nudity", "toplessness"),
    ]
    assert len({item.link_id for item in findings}) == 1
    assert findings[0].link_id is not None
    separate = _summarize(
        [_finding()], _classification(VIOLENCE, "gore"), _classification(VIOLENCE, "choking")
    )
    assert separate[0].link_id != findings[0].link_id


def test_expansion_skips_subcategories_a_specific_detector_group_produced():
    findings = _summarize(
        [
            _finding(NUDITY, "bareButtocks", "BUTTOCKS_EXPOSED"),
            _finding(NUDITY, "nudity", "FEMALE_BREAST_EXPOSED"),
        ],
        _classification(NUDITY, "bareButtocks", 2),
        _classification(NUDITY, "toplessness", 2),
        severities={NUDITY: 2},
    )

    assert _shape(findings) == [
        ("nudity", "bareButtocks", Severity.MEDIUM, "description_model"),
        ("nudity", "toplessness", Severity.MEDIUM, "description_model"),
    ]
    assert [item.label for item in findings] == ["BUTTOCKS_EXPOSED", "FEMALE_BREAST_EXPOSED"]
    assert findings[0].link_id and findings[0].link_id == findings[1].link_id


def test_general_group_stays_general_when_every_classification_is_covered():
    findings = _summarize(
        [
            _finding(NUDITY, "bareButtocks", "BUTTOCKS_EXPOSED"),
            _finding(NUDITY, "nudity", "FEMALE_BREAST_EXPOSED"),
        ],
        _classification(NUDITY, "bareButtocks", 3),
    )

    assert [(item.subcategory.value, item.label) for item in findings] == [
        ("bareButtocks", "BUTTOCKS_EXPOSED"),
        ("nudity", "FEMALE_BREAST_EXPOSED"),
    ]
    assert findings[0].link_id and findings[0].link_id == findings[1].link_id


def test_specific_detector_finding_takes_its_matching_classification_level():
    buttocks, genitalia = _summarize(
        [
            _finding(NUDITY, "bareButtocks", "BUTTOCKS_EXPOSED"),
            _finding(NUDITY, "exposedGenitalia", "GENITALIA_EXPOSED"),
        ],
        _classification(NUDITY, "bareButtocks", 2),
        _classification(NUDITY, "exposedGenitalia", 3),
        severities={NUDITY: 3},
    )

    assert _shape([buttocks, genitalia]) == [
        ("nudity", "bareButtocks", Severity.MEDIUM, "description_model"),
        ("nudity", "exposedGenitalia", Severity.HIGH, "description_model"),
    ]
