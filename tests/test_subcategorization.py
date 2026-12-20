import json

import pytest

from scanner.evaluation.subcategorization import (
    SUBCATEGORIZATION_RESULT_VERSION,
    SubcategorizationFallbackReason,
    SubcategorizationMethod,
    SubcategorizationResult,
    subcategorize_detector_label,
    subcategorize_qwen_response,
)
from scanner.models import McfCategory, McfCategoryFamily


def test_subcategorization_result_records_specific_model_provenance():
    result = SubcategorizationResult(
        category=McfCategoryFamily.NUDITY,
        subcategory=McfCategory("bareButtocks"),
        method=SubcategorizationMethod.QWEN_SUMMARY,
        producer="qwen_segment_summary",
        model_id="mlx-community/Qwen3-VL-8B-Instruct-4bit",
        model_revision="managed-artifact-v1",
        confidence=0.92,
        decision_evidence=("bare buttocks are visibly exposed",),
    )

    assert result.version == SUBCATEGORIZATION_RESULT_VERSION
    assert result.fallback_reason is None


def test_subcategorization_result_treats_general_classification_as_successful_fallback():
    result = SubcategorizationResult(
        category=McfCategoryFamily.VIOLENCE,
        subcategory=McfCategory("violence"),
        method=SubcategorizationMethod.GENERAL_FALLBACK,
        producer="siglip2_moderation_violence",
        confidence=0.81,
        fallback_reason=SubcategorizationFallbackReason.GENERAL_ONLY_POLICY,
    )

    assert result.subcategory.value == "violence"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        (
            {"subcategory": McfCategory("swearing")},
            "Subcategory does not belong to category",
        ),
        (
            {"confidence": float("nan")},
            "confidence must be between 0 and 1",
        ),
        (
            {"fallback_reason": None},
            "General classifications require a fallback reason",
        ),
    ],
)
def test_subcategorization_result_rejects_invalid_fallbacks(overrides, message):
    values = {
        "category": McfCategoryFamily.NUDITY,
        "subcategory": McfCategory("nudity"),
        "method": SubcategorizationMethod.GENERAL_FALLBACK,
        "producer": "nudenet",
        "confidence": 0.8,
        "fallback_reason": SubcategorizationFallbackReason.GENERAL_ONLY_POLICY,
    }
    values.update(overrides)

    with pytest.raises(ValueError, match=message):
        SubcategorizationResult(**values)


def test_subcategorization_result_requires_qwen_model_provenance():
    with pytest.raises(ValueError, match="requires model provenance"):
        SubcategorizationResult(
            category=McfCategoryFamily.NUDITY,
            subcategory=McfCategory("toplessness"),
            method=SubcategorizationMethod.QWEN_SUMMARY,
            producer="qwen_segment_summary",
        )


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("BUTTOCKS_EXPOSED", "bareButtocks"),
        ("FEMALE_GENITALIA_EXPOSED", "exposedGenitalia"),
        ("MALE_GENITALIA_EXPOSED", "exposedGenitalia"),
    ],
)
def test_nudenet_exact_labels_map_to_specific_subcategories(label, expected):
    result = subcategorize_detector_label(
        producer="nudenet",
        category=McfCategoryFamily.NUDITY,
        label=label,
        confidence=0.9,
    )

    assert result.subcategory == McfCategory(expected)
    assert result.method == SubcategorizationMethod.DETERMINISTIC_LABEL
    assert result.fallback_reason is None


@pytest.mark.parametrize("label", ["FEMALE_BREAST_EXPOSED", "ANUS_EXPOSED"])
def test_nudenet_ambiguous_labels_keep_the_nudity_fallback(label):
    result = subcategorize_detector_label(
        producer="nudenet",
        category=McfCategoryFamily.NUDITY,
        label=label,
        confidence=0.9,
    )

    assert result.subcategory == McfCategory("nudity")
    assert result.method == SubcategorizationMethod.GENERAL_FALLBACK
    assert result.fallback_reason == SubcategorizationFallbackReason.UNSUPPORTED_LABEL


def test_language_fallback_is_swearing():
    result = subcategorize_detector_label(
        producer="better_profanity",
        category=McfCategoryFamily.LANGUAGE,
        label="detected-token",
        confidence=0.9,
    )

    assert result.subcategory == McfCategory("swearing")
    assert result.fallback_reason == SubcategorizationFallbackReason.UNSUPPORTED_LABEL


def _qwen_response(*classifications, objectionable=True, summary="Visible content summary."):
    return json.dumps(
        {
            "version": 1,
            "objectionable": objectionable,
            "summary": summary,
            "classifications": list(classifications),
        }
    )


def _qwen_classification(family, subcategory, confidence=0.95, severity=None):
    classification = {
        "family": family,
        "subcategory": subcategory,
        "confidence": confidence,
        "evidence": "Visible evidence supports this exact category.",
    }
    if severity is not None:
        classification["severity"] = severity
    return classification


def test_qwen_specific_result_requires_an_explicit_evaluated_threshold():
    response = _qwen_response(
        _qwen_classification("nudity", "bareButtocks", confidence=0.94)
    )

    unevaluated = subcategorize_qwen_response(
        response, (McfCategoryFamily.NUDITY,)
    )
    accepted = subcategorize_qwen_response(
        response,
        (McfCategoryFamily.NUDITY,),
        minimum_confidence=0.9,
    )

    assert unevaluated.valid_output is True
    assert unevaluated.reported_subcategories == (McfCategory("bareButtocks"),)
    assert unevaluated.results[0].subcategory == McfCategory("nudity")
    assert (
        unevaluated.results[0].fallback_reason
        == SubcategorizationFallbackReason.INSUFFICIENT_EVIDENCE
    )
    assert accepted.results[0].subcategory == McfCategory("bareButtocks")
    assert accepted.results[0].method == SubcategorizationMethod.QWEN_SUMMARY


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        ("not JSON", SubcategorizationFallbackReason.INVALID_OUTPUT),
        (
            json.dumps(
                {
                    "version": True,
                    "objectionable": True,
                    "summary": "Visible content summary.",
                    "classifications": [
                        _qwen_classification("nudity", "bareButtocks")
                    ],
                }
            ),
            SubcategorizationFallbackReason.INVALID_OUTPUT,
        ),
        # Unrequested families are ignored, leaving the requested one uncovered.
        (
            _qwen_response(_qwen_classification("violence", "weapons")),
            SubcategorizationFallbackReason.INVALID_OUTPUT,
        ),
        (
            _qwen_response(
                _qwen_classification("weapons", "gun"), _qwen_classification("gore", "gore")
            ),
            SubcategorizationFallbackReason.INVALID_OUTPUT,
        ),
        (
            _qwen_response(
                {**_qwen_classification("nudity", "bareButtocks"), "confidence": 2},
                _qwen_classification("violence", "weapons"),
            ),
            SubcategorizationFallbackReason.INVALID_OUTPUT,
        ),
        (
            _qwen_response(_qwen_classification("nudity", "bareButtocks"), "nudity"),
            SubcategorizationFallbackReason.INVALID_OUTPUT,
        ),
        (
            _qwen_response(
                _qwen_classification("nudity", "bareButtocks"),
                {
                    key: value
                    for key, value in _qwen_classification("nudity", "nudity").items()
                    if key != "family"
                },
            ),
            SubcategorizationFallbackReason.INVALID_OUTPUT,
        ),
        (
            _qwen_response(
                _qwen_classification("nudity", "bareButtocks"),
                {**_qwen_classification("nudity", "nudity"), "family": 7},
            ),
            SubcategorizationFallbackReason.INVALID_OUTPUT,
        ),
        (
            _qwen_response(
                _qwen_classification("nudity", "bareButtocks"),
                *[_qwen_classification("weapons", "gun")] * 8,
            ),
            SubcategorizationFallbackReason.INVALID_OUTPUT,
        ),
        (
            _qwen_response(_qwen_classification("nudity", "weapons")),
            SubcategorizationFallbackReason.OUT_OF_FAMILY,
        ),
        (
            _qwen_response(
                _qwen_classification("nudity", "bareButtocks"),
                {**_qwen_classification("nudity", "exposedGenitalia"), "evidence": " "},
            ),
            SubcategorizationFallbackReason.INVALID_OUTPUT,
        ),
        (
            _qwen_response(
                _qwen_classification("nudity", "bareButtocks"),
                _qwen_classification("nudity", "weapons"),
            ),
            SubcategorizationFallbackReason.OUT_OF_FAMILY,
        ),
        (
            _qwen_response(*[_qwen_classification("nudity", "bareButtocks")] * 5),
            SubcategorizationFallbackReason.INVALID_OUTPUT,
        ),
    ],
)
def test_qwen_malformed_or_out_of_family_output_fails_closed(response, reason):
    result = subcategorize_qwen_response(
        response, (McfCategoryFamily.NUDITY,)
    )

    assert result.valid_output is False
    assert result.results[0].subcategory == McfCategory("nudity")
    assert result.results[0].fallback_reason == reason


def test_qwen_clean_result_is_valid_and_keeps_detector_fallbacks():
    result = subcategorize_qwen_response(
        _qwen_response(objectionable=False),
        (McfCategoryFamily.NUDITY, McfCategoryFamily.VIOLENCE),
        minimum_confidence=0.9,
    )

    assert result.valid_output is True
    assert result.objectionable is False
    assert [item.subcategory.value for item in result.results] == ["nudity", "violence"]
    assert all(
        item.fallback_reason == SubcategorizationFallbackReason.INSUFFICIENT_EVIDENCE
        for item in result.results
    )


def test_qwen_response_requires_every_requested_family_once():
    result = subcategorize_qwen_response(
        _qwen_response(_qwen_classification("nudity", "nudity")),
        (McfCategoryFamily.NUDITY, McfCategoryFamily.VIOLENCE),
    )

    assert result.valid_output is False
    assert [item.subcategory.value for item in result.results] == ["nudity", "violence"]


@pytest.mark.parametrize("summary", ["", "  "])
def test_qwen_clean_result_accepts_a_blank_summary(summary):
    result = subcategorize_qwen_response(
        _qwen_response(objectionable=False, summary=summary),
        (McfCategoryFamily.VIOLENCE,),
    )

    assert result.valid_output is True
    assert result.objectionable is False
    assert result.explanation == ""


def test_qwen_objectionable_result_still_requires_a_summary():
    result = subcategorize_qwen_response(
        _qwen_response(_qwen_classification("violence", "gore"), summary=" "),
        (McfCategoryFamily.VIOLENCE,),
    )

    assert result.valid_output is False


@pytest.mark.parametrize(
    ("classifications", "expected"),
    [
        (
            [
                _qwen_classification("violence", "choking", severity=2),
                _qwen_classification("violence", "gore", severity=3),
            ],
            "gore",
        ),
        (
            [
                _qwen_classification("violence", "violence", severity=2, confidence=0.99),
                _qwen_classification("violence", "punching", severity=2, confidence=0.5),
            ],
            "punching",
        ),
        (
            [
                _qwen_classification("violence", "kicking", confidence=0.9),
                _qwen_classification("violence", "punching", severity=1, confidence=0.6),
                _qwen_classification("violence", "slapping", severity=1, confidence=0.8),
                _qwen_classification("violence", "stabbing", severity=1, confidence=0.8),
            ],
            "slapping",
        ),
    ],
)
def test_qwen_duplicate_family_classifications_choose_one_deterministically(
    classifications, expected
):
    result = subcategorize_qwen_response(
        _qwen_response(*classifications, _qwen_classification("nudity", "nudity")),
        (McfCategoryFamily.VIOLENCE, McfCategoryFamily.NUDITY),
        minimum_confidence=0.0,
    )

    assert result.valid_output is True
    assert result.reported_subcategories == (McfCategory(expected), McfCategory("nudity"))
    assert result.results[0].subcategory == McfCategory(expected)
    assert result.results[0].confidence == next(
        item["confidence"] for item in classifications if item["subcategory"] == expected
    )


def test_qwen_lists_every_classification_in_rank_order_once_per_subcategory():
    result = subcategorize_qwen_response(
        _qwen_response(
            _qwen_classification("violence", "choking", confidence=0.7, severity=2),
            _qwen_classification("violence", "gore", confidence=0.8, severity=3),
            _qwen_classification("violence", "choking", confidence=0.9, severity=2),
            _qwen_classification("violence", "violence", confidence=0.99, severity=2),
            _qwen_classification("nudity", "nudity", severity=1),
        ),
        (McfCategoryFamily.VIOLENCE, McfCategoryFamily.NUDITY),
    )

    assert result.reported_subcategories == (McfCategory("gore"), McfCategory("nudity"))
    assert [
        (item.family.value, item.subcategory.value, item.confidence, item.severity)
        for item in result.classifications
    ] == [
        ("violence", "gore", 0.8, 3),
        ("violence", "choking", 0.9, 2),
        ("violence", "violence", 0.99, 2),
        ("nudity", "nudity", 0.95, 1),
    ]
    assert result.classifications[0].evidence == "Visible evidence supports this exact category."


@pytest.mark.parametrize(
    "response",
    [
        _qwen_response(objectionable=False),
        _qwen_response(_qwen_classification("violence", "bareButtocks")),
        "not json",
    ],
)
def test_qwen_clean_or_invalid_replies_list_no_classifications(response):
    result = subcategorize_qwen_response(response, (McfCategoryFamily.VIOLENCE,))

    assert result.classifications == ()


def test_qwen_ignores_classifications_for_unrequested_families():
    result = subcategorize_qwen_response(
        _qwen_response(
            _qwen_classification("violence", "choking", severity=2),
            _qwen_classification("weapons", "gun", severity=3),
            _qwen_classification("violence", "gore", severity=3),
            _qwen_classification("nudity", "toplessness", severity=3),
            _qwen_classification("gore", "gore", severity=3),
        ),
        (McfCategoryFamily.VIOLENCE,),
    )

    assert result.valid_output is True
    assert result.reported_subcategories == (McfCategory("gore"),)
    assert [item.subcategory.value for item in result.classifications] == ["gore", "choking"]


def test_qwen_ignored_objects_fit_within_the_total_allowance():
    result = subcategorize_qwen_response(
        _qwen_response(
            _qwen_classification("nudity", "bareButtocks"),
            *[_qwen_classification("weapons", "gun")] * 7,
        ),
        (McfCategoryFamily.NUDITY,),
    )

    assert result.valid_output is True
