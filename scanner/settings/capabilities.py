"""Fast, offline declarations of the model backends this runtime may start.

This module uses package metadata plus bounded, cached runtime probes.  It must stay safe
to call from the capabilities API and request validation: no model loads, cache creation,
or downloads belong here.  Packagers and tests may supply a precise dependency and
provider inventory through :class:`CapabilityEnvironment`.
"""

from __future__ import annotations

from typing import Literal

from scanner.models import ModelCapability, ModelDownloadState
from scanner.runtime.apple_speech.helper import MINIMUM_MACOS

from .audio_sensitivity import SENTENCE_FILTER_IDS
from .audio_sensitivity_capabilities import DISPLAY_NAMES as SENTENCE_FILTER_DISPLAY_NAMES
from .audio_sensitivity_capabilities import sentence_filter_capabilities
from .model_runtime import (
    CapabilityEnvironment as CapabilityEnvironment,
)
from .model_runtime import (
    current_environment as current_environment,
)
from .model_runtime import version_at_least

# d1-3B's remote model code needs this transformers release or newer.
D1_MIN_TRANSFORMERS = (5, 14)
# Cohere Transcribe 2 (`cohere_asr_v2`) is native to transformers from this release.
COHERE_TRANSCRIBE_MIN_TRANSFORMERS = (5, 27)

AvailabilityReason = Literal[
    "unsupported_platform",
    "unsupported_architecture",
    "unsupported_os_version",
    "missing_package",
    "missing_provider",
    "deferred_gap",
    "unsupported_dependency_version",
]

TARGET_IDS = ("macos-arm64", "windows-x64", "linux-x86_64")
DEFAULT_AUDIO_MODEL = "whisper"
APPLE_SPEECH_MODEL = "apple_speech"
DEFAULT_AUDIO_FILTER = "better_profanity"
DEFAULT_QWEN_MODEL = "qwen3-vl-8b-instruct-4bit"
QWEN38_27B_MODEL = "qwen38-27b-instruct-4bit"
QWEN38_27B_VIDEO_MODEL = "qwen38-27b"
COHERE_TRANSCRIBE_MODELS = ("cohere_transcribe", "cohere_transcribe_nano")
SUPPORTED_AUDIO_MODELS = (
    DEFAULT_AUDIO_MODEL,
    "mlx_whisper",
    "whisper_turbo",
    "mlx_whisper_turbo",
    APPLE_SPEECH_MODEL,
    *COHERE_TRANSCRIBE_MODELS,
)
SUPPORTED_AUDIO_FILTERS = (
    DEFAULT_AUDIO_FILTER,
    "glin_profanity",
    "alt_profanity_check",
    "qwen",
    *SENTENCE_FILTER_IDS,
)
SUPPORTED_AUDIO_FILTER_SELECTIONS = SUPPORTED_AUDIO_FILTERS + ("alt-profanity-check",)
FALLBACK_VIDEO_MODEL = "nudenet"
RECOMMENDED_VIDEO_MODEL = "qwen3-vl-8b"
# Listed in selection order: clients fall back to the first available entry, which is
# Qwen3-VL 8B where MLX runs and NudeNet elsewhere.
SUPPORTED_VIDEO_MODELS = (
    RECOMMENDED_VIDEO_MODEL,
    "qwen3-vl-4b",
    QWEN38_27B_VIDEO_MODEL,
    FALLBACK_VIDEO_MODEL,
    "image_safety_gate",
    "siglip2_moderation_nsfw",
    "siglip2_moderation_violence",
    "shieldstral",
    "d1-3b",
)
SUPPORTED_QWEN_MODELS = (DEFAULT_QWEN_MODEL, "qwen3-vl-4b-instruct-4bit", QWEN38_27B_MODEL)
QWEN35_9B_MODEL = "qwen35-9b-4bit"
SUPPORTED_QWEN_LANGUAGE_REPLAY_MODELS = (*SUPPORTED_QWEN_MODELS, QWEN35_9B_MODEL)
RECOMMENDED_QWEN_MODEL = DEFAULT_QWEN_MODEL
_MLX_VLM_PACKAGES = ("mlx_vlm", "mlx", "huggingface_hub", "PIL", "numpy")

DISPLAY_NAMES = {
    "whisper": "Whisper Base (faster-whisper)",
    "mlx_whisper": "Whisper Base (mlx-whisper)",
    "whisper_turbo": "Whisper Turbo (faster-whisper)",
    "mlx_whisper_turbo": "Whisper Turbo (mlx-whisper)",
    APPLE_SPEECH_MODEL: "Apple Speech",
    "cohere_transcribe": "Cohere Transcribe 2",
    "cohere_transcribe_nano": "Cohere Transcribe 2 Nano",
    "better_profanity": "better-profanity",
    "glin_profanity": "glin-profanity",
    "alt_profanity_check": "alt-profanity-check",
    "qwen": "Qwen (multilingual)",
    "nudenet": "NudeNet",
    "image_safety_gate": "Image Safety Gate",
    "siglip2_moderation_nsfw": "SigLIP2 Moderation — NSFW",
    "siglip2_moderation_violence": "SigLIP2 Moderation — Violence",
    "shieldstral": "Shieldstral",
    "qwen3-vl-8b": "Qwen3-VL 8B",
    "qwen3-vl-4b": "Qwen3-VL 4B",
    QWEN38_27B_VIDEO_MODEL: "Qwen3.8-27B",
    "d1-3b": "d1-3B",
    "qwen3_vl": "Qwen enrichment",
    **SENTENCE_FILTER_DISPLAY_NAMES,
}
QWEN_MODEL_DISPLAY_NAMES = {
    "qwen3-vl-8b-instruct-4bit": "Qwen3-VL 8B",
    "qwen3-vl-4b-instruct-4bit": "Qwen3-VL 4B",
    QWEN38_27B_MODEL: DISPLAY_NAMES[QWEN38_27B_VIDEO_MODEL],
}

class CapabilityUnavailableError(ValueError):
    """A selected or required backend cannot run in this packaged runtime."""


def _download(
    backend_id: str, weight_requirement: Literal["none", "on_demand"]
) -> ModelDownloadState:
    if weight_requirement == "none":
        return ModelDownloadState(state="not_required")
    # This read verifies only the manifest-controlled cache. It never imports a model,
    # creates a directory, contacts the network, or starts acquisition.
    from scanner.model_acquisition import get_acquisition_service

    return get_acquisition_service().backend_status(backend_id)


def _capability(
    backend_id: str,
    stage: Literal["audio", "detector", "enrichment"],
    *,
    available: bool,
    reason: AvailabilityReason | None = None,
    device: Literal["cpu", "cuda", "coreml", "metal", "mlx", "none"] = "none",
    weight_requirement: Literal["none", "on_demand"] = "on_demand",
    enrichment_behavior: Literal["none", "qwen_summary", "detector_findings_only"] = "none",
) -> ModelCapability:
    """Build one backend capability record from availability and device information."""
    return ModelCapability(
        id=backend_id,
        display_name=DISPLAY_NAMES[backend_id],
        recommended=backend_id == RECOMMENDED_VIDEO_MODEL,
        stage=stage,
        availability="available" if available else "unavailable",
        reason=None if available else reason,
        device=device if available else "none",
        weight_requirement=weight_requirement,
        download=_download(backend_id, weight_requirement),
        enrichment_behavior=enrichment_behavior,
    )


def _missing_package(environment: CapabilityEnvironment, *packages: str) -> bool:
    return not all(environment.package_available(package) for package in packages)


def _target_failure(
    environment: CapabilityEnvironment,
) -> AvailabilityReason | None:
    if environment.target_id != "unsupported":
        return None
    if environment.system in {"Darwin", "Windows", "Linux"}:
        return "unsupported_architecture"
    return "unsupported_platform"


def _apple_speech_capability(environment: CapabilityEnvironment) -> ModelCapability:
    reason = _target_failure(environment)
    if reason is None:
        if environment.target_id != "macos-arm64":
            reason = "unsupported_platform"
        elif not version_at_least(environment.macos_version, (MINIMUM_MACOS,)):
            reason = "unsupported_os_version"
        elif not environment.apple_speech_runtime:
            reason = "missing_package"
    return _capability(
        APPLE_SPEECH_MODEL,
        "audio",
        available=reason is None,
        reason=reason,
        weight_requirement="none",
    )


def model_capabilities(
    environment: CapabilityEnvironment | None = None,
) -> tuple[ModelCapability, ...]:
    """Return the complete, ordered capability matrix for one injected environment."""

    environment = environment or current_environment()
    target_failure = _target_failure(environment)

    def standard(
        backend_id: str,
        stage: Literal["audio", "detector"],
        packages: tuple[str, ...],
        *,
        device: Literal["cpu", "cuda", "coreml", "metal", "mlx"] = "cpu",
        provider: str | None = None,
        weight_requirement: Literal["none", "on_demand"] = "on_demand",
    ) -> ModelCapability:
        """Create a standard model capability using the supplied backend metadata."""
        if target_failure:
            return _capability(
                backend_id,
                stage,
                available=False,
                reason=target_failure,
                weight_requirement=weight_requirement,
            )
        if _missing_package(environment, *packages):
            return _capability(
                backend_id,
                stage,
                available=False,
                reason="missing_package",
                weight_requirement=weight_requirement,
            )
        if provider is not None and provider not in environment.providers:
            return _capability(
                backend_id,
                stage,
                available=False,
                reason="missing_provider",
                weight_requirement=weight_requirement,
            )
        return _capability(
            backend_id,
            stage,
            available=True,
            device=device,
            weight_requirement=weight_requirement,
        )

    whisper_device: Literal["cuda", "cpu"] = (
        "cuda"
        if environment.target_id in {"windows-x64", "linux-x86_64"}
        and "cuda" in environment.ctranslate2_devices
        else "cpu"
    )
    capabilities: list[ModelCapability] = [
        *(
            standard(backend_id, "audio", ("faster_whisper",), device=whisper_device)
            for backend_id in ("whisper", "whisper_turbo")
        ),
        *(
            standard(backend_id, "audio", ("mlx_whisper", "mlx"), device="mlx")
            if environment.target_id == "macos-arm64"
            else _capability(
                backend_id,
                "audio",
                available=False,
                reason=target_failure or "unsupported_platform",
            )
            for backend_id in ("mlx_whisper", "mlx_whisper_turbo")
        ),
        _apple_speech_capability(environment),
        *(
            _transformers_gated(
                environment,
                standard,
                backend_id,
                "audio",
                ("torch", "torchaudio", "transformers", "safetensors"),
                COHERE_TRANSCRIBE_MIN_TRANSFORMERS,
            )
            for backend_id in COHERE_TRANSCRIBE_MODELS
        ),
        standard("better_profanity", "audio", ("better_profanity",), weight_requirement="none"),
        standard(
            "glin_profanity",
            "audio",
            ("glin_profanity",),
            weight_requirement="none",
        ),
        standard(
            "alt_profanity_check",
            "audio",
            ("profanity_check",),
            weight_requirement="none",
        ),
        standard(
            "nudenet",
            "detector",
            ("nudenet", "onnxruntime"),
            device=environment.onnx_device,
            provider="CPUExecutionProvider",
            weight_requirement="none",
        ),
        standard(
            "image_safety_gate",
            "detector",
            (
                "numpy",
                "onnxruntime",
                "torch",
                "transformers",
                "huggingface_hub",
                "PIL",
                "timm",
                "safetensors",
            ),
            device=environment.torch_device,
            provider="CPUExecutionProvider",
        ),
        standard(
            "siglip2_moderation_nsfw",
            "detector",
            ("numpy", "onnxruntime", "torch", "transformers", "huggingface_hub", "PIL"),
            device=environment.torch_device,
            provider="CPUExecutionProvider",
        ),
        standard(
            "siglip2_moderation_violence",
            "detector",
            ("numpy", "onnxruntime", "torch", "transformers", "huggingface_hub", "PIL"),
            device=environment.torch_device,
            provider="CPUExecutionProvider",
        ),
        *(
            standard(backend_id, "detector", _MLX_VLM_PACKAGES, device="mlx")
            if environment.target_id == "macos-arm64"
            else _capability(
                backend_id,
                "detector",
                available=False,
                reason=target_failure or "unsupported_platform",
            )
            for backend_id in ("shieldstral", "qwen3-vl-8b", "qwen3-vl-4b", QWEN38_27B_VIDEO_MODEL)
        ),
        _d1_capability(environment, standard),
    ]
    capabilities.extend(
        sentence_filter_capabilities(
            environment,
            standard,
            lambda backend_id, reason: _capability(
                backend_id, "audio", available=False, reason=reason
            ),
            capabilities,
        )
    )

    if target_failure:
        qwen = _capability("qwen3_vl", "enrichment", available=False, reason=target_failure)
    elif environment.target_id in {"windows-x64", "linux-x86_64"}:
        qwen = _capability(
            "qwen3_vl",
            "enrichment",
            available=False,
            reason="deferred_gap",
            enrichment_behavior="detector_findings_only",
        )
    elif _missing_package(environment, "huggingface_hub", "mlx_vlm", "mlx"):
        qwen = _capability("qwen3_vl", "enrichment", available=False, reason="missing_package")
    else:
        qwen = _capability(
            "qwen3_vl",
            "enrichment",
            available=True,
            device="mlx",
            enrichment_behavior="qwen_summary",
        )
    capabilities.extend(
        [
            qwen.model_copy(
                update={
                    "id": "qwen",
                    "display_name": DISPLAY_NAMES["qwen"],
                    "stage": "audio",
                    "enrichment_behavior": "none",
                }
            ),
            qwen,
        ]
    )
    return tuple(capabilities)


def d1_transformers_supported(environment: CapabilityEnvironment | None = None) -> bool:
    """Whether the installed transformers can run d1-3B's pinned remote code."""
    environment = environment or current_environment()
    return version_at_least(environment.package_version("transformers"), D1_MIN_TRANSFORMERS)


def _transformers_gated(
    environment: CapabilityEnvironment,
    standard,
    backend_id: str,
    stage: Literal["audio", "detector"],
    packages: tuple[str, ...],
    minimum: tuple[int, ...],
) -> ModelCapability:
    """A PyTorch backend that also needs ``minimum`` or a newer transformers release."""
    capability = standard(backend_id, stage, packages, device=environment.torch_device)
    if capability.availability == "available" and not version_at_least(
        environment.package_version("transformers"), minimum
    ):
        return _capability(backend_id, stage, available=False,
                           reason="unsupported_dependency_version")
    return capability


def _d1_capability(environment: CapabilityEnvironment, standard) -> ModelCapability:
    return _transformers_gated(
        environment,
        standard,
        "d1-3b",
        "detector",
        ("torch", "transformers", "PIL", "safetensors"),
        D1_MIN_TRANSFORMERS,
    )


def capability_for(
    backend_id: str,
    *,
    environment: CapabilityEnvironment | None = None,
) -> ModelCapability:
    backend_id = {"alt-profanity-check": "alt_profanity_check"}.get(backend_id, backend_id)
    for capability in model_capabilities(environment):
        if capability.id == backend_id:
            return capability
    raise ValueError(f"Unsupported model backend: {backend_id}")


def require_available(
    backend_id: str,
    *,
    environment: CapabilityEnvironment | None = None,
) -> ModelCapability:
    capability = capability_for(backend_id, environment=environment)
    if capability.availability == "unavailable":
        detail = capability.reason.replace("_", " ") if capability.reason else "unavailable"
        if backend_id == APPLE_SPEECH_MODEL:
            if capability.reason == "unsupported_os_version":
                detail = f"requires macOS {MINIMUM_MACOS} or later"
            elif capability.reason == "missing_package":
                detail = "requires the Editarr macOS app or Command Line Tools with a macOS 26 SDK"
        raise CapabilityUnavailableError(f"{capability.display_name} is unavailable: {detail}")
    return capability


def default_video_model(environment: CapabilityEnvironment | None = None) -> str:
    """The recommended video model where it can run, otherwise NudeNet."""
    recommended = capability_for(RECOMMENDED_VIDEO_MODEL, environment=environment)
    if recommended.availability == "available":
        return RECOMMENDED_VIDEO_MODEL
    return FALLBACK_VIDEO_MODEL


def qwen_enrichment_capability(
    environment: CapabilityEnvironment | None = None,
) -> ModelCapability:
    return capability_for("qwen3_vl", environment=environment)
