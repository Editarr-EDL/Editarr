"""Model ids accepted by `run --model`.

Named ids cover the evaluated Hugging Face candidates and Editarr's own detectors. Any
other Hugging Face text classifier can be scored as `hf:OWNER/REPO` (Transformers) or
`m2v:OWNER/REPO` (Model2Vec), optionally `...@LABEL` to name the positive class; its
results are stored under a sanitized id such as `hf-owner-repo`.
"""

from __future__ import annotations

import re

from .base import AudioBackend, BackendUnavailable
from .blasphemy import NoBlasphemy, QwenBlasphemy
from .cbx import CbxClassifier
from .editarr_detectors import PROFANITY_FILTERS, QWEN_MODELS, ProfanityFilter, QwenLanguage
from .text_classifiers import Model2VecClassifier, TransformersClassifier

HF_CANDIDATES = {
    "uget-sexual-content": (
        "hf", "uget/sexual_content_dection", "uget sexual_content_dection (mBERT)",
    ),
    "enguard-tiny-2m": (
        "m2v", "enguard/tiny-guard-2m-en-prompt-sexual-content-binary-moderation",
        "enguard tiny-guard 2M (Model2Vec)",
    ),
    "enguard-tiny-8m": (
        "m2v", "enguard/tiny-guard-8m-en-prompt-sexual-content-binary-moderation",
        "enguard tiny-guard 8M (Model2Vec)",
    ),
    "enguard-small-32m": (
        "m2v", "enguard/small-guard-32m-en-prompt-sexual-content-binary-moderation",
        "enguard small-guard 32M (Model2Vec)",
    ),
}
_CBX_REPO = "CobuildX-AI/cbx-indic-profanity-detector-17M"
CBX_MODELS = {
    "cbx-indic-17m": (("offensive",), "CobuildX indic profanity 17M: offensive head"),
    "cbx-indic-17m-sexprof": (("profanity", "sexual"),
                              "CobuildX indic profanity 17M: max(profanity, sexual)"),
}
BLASPHEMY_MODELS = ("no-blasphemy", *(f"{model}-blasphemy" for model in QWEN_MODELS))
NAMED_MODELS = (*HF_CANDIDATES, *CBX_MODELS, *QWEN_MODELS, *PROFANITY_FILTERS, *BLASPHEMY_MODELS)
_GENERIC = re.compile(r"(hf|m2v):([A-Za-z0-9][\w.-]*/[\w.-]+)(?:@(.+))?\Z")


def result_id(model: str) -> str:
    """The results-file id for a model argument."""
    match = _GENERIC.match(model)
    if not match:
        return model
    kind, repo, label = match.groups()
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", f"{kind}-{repo}{'-' + label if label else ''}")
    return slug.strip("-").lower()[:100]


def create_backend(model: str, *, allow_downloads: bool = False) -> AudioBackend:
    if model in HF_CANDIDATES:
        kind, repo, name = HF_CANDIDATES[model]
        label = None
    elif match := _GENERIC.match(model):
        kind, repo, label = match.groups()
        name = repo
    elif model in CBX_MODELS:
        heads, name = CBX_MODELS[model]
        return CbxClassifier(model, _CBX_REPO, heads, display_name=name,
                             allow_downloads=allow_downloads)
    elif model in QWEN_MODELS:
        return QwenLanguage(model)
    elif model in PROFANITY_FILTERS:
        return ProfanityFilter(model)
    elif model == "no-blasphemy":
        return NoBlasphemy(allow_downloads=allow_downloads)
    elif model in BLASPHEMY_MODELS:
        return QwenBlasphemy(model.removesuffix("-blasphemy"))
    else:
        raise BackendUnavailable(
            f"Unknown model {model!r}; use one of {', '.join(NAMED_MODELS)}, "
            "hf:OWNER/REPO or m2v:OWNER/REPO"
        )
    model_id = result_id(model)
    if kind == "hf":
        return TransformersClassifier(model_id, repo, display_name=name, label=label,
                                      allow_downloads=allow_downloads)
    return Model2VecClassifier(model_id, repo, display_name=name, label=label,
                               allow_downloads=allow_downloads)


__all__ = ["NAMED_MODELS", "AudioBackend", "BackendUnavailable", "create_backend", "result_id"]
