# Model artifact and helper notices

Editarr does not bundle model weights in an installer. Downloadable artifacts are
fetched on demand at the immutable revisions recorded in
[`scanner/model-manifest-v1.json`](../scanner/model-manifest-v1.json), verified before
use, and stored below the resolved `RuntimePaths.model_cache` directory. The manifest is
the machine-readable source of truth for exact filenames, byte sizes, integrity values,
upstream sources, and license metadata.

## Downloaded model inventory

| Backend/artifact | Upstream revision | Expected bytes | License status |
| --- | --- | ---: | --- |
| Faster-Whisper base | `Systran/faster-whisper-base@ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66` | 147,882,941 | MIT declared |
| MLX Whisper base | `mlx-community/whisper-base-mlx@1e3e249fb8d01c655324bd6841b1deadffd6d04c` | 143,724,466 | Undeclared |
| Faster-Whisper large-v3-turbo | `dropbox-dash/faster-whisper-large-v3-turbo@0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf` | 1,621,665,983 | MIT declared |
| MLX Whisper large-v3-turbo | `mlx-community/whisper-large-v3-turbo@a4aaeec0636e6fef84abdcbe3544cb2bf7e9f6fb` | 1,613,977,880 | Undeclared |
| Cohere Transcribe 2 | `CohereLabs/cohere-transcribe-2.0@e7a14c47621a0b2f905fe22e42f601ac0e218201` | 4,298,293,756 | Apache-2.0 declared |
| Cohere Transcribe 2 Nano | `CohereLabs/cohere-transcribe-2.0-nano@d99838e261282b5198596c33d7a106ca66230ff0` | 915,617,602 | Apache-2.0 declared |
| WD v3 taggers: ViT, ConvNeXt, SwinV2, ViT Large, EVA02 Large | pinned separately in the manifest | 378,844,778–1,260,954,141 each | Apache-2.0 declared |
| Stable Diffusion safety checker | `CompVis/stable-diffusion-safety-checker@cb41f3a270d63d454d385fc2e4f571c487c253c5` | 1,216,072,194 | Undeclared |
| Image Safety Classifier S | `OwenElliott/image-safety-classifier-s@015042b0eab17f1b17f2986527386346fb0d94be` | 22,648,677 | MIT declared |
| SigLIP2 base encoder | `google/siglip2-base-patch16-256@3f9f96cb90da5dbc758b01813f2f6f1aee24c1ab` | 1,539,637,736 | Apache-2.0 declared |
| SigLIP2 NSFW and violence heads | `khasinski/siglip2-moderation-heads@b88fe03369e3dc6aa9887cd3b4cd3e9b7cf76ee5` | 789,337 / 789,349 | Apache-2.0 declared |
| Qwen3-VL 4B Instruct 4-bit | `mlx-community/Qwen3-VL-4B-Instruct-4bit@2fd8dacbdb8f1e54b8c005f081ec5bf79c56376b` | 3,109,729,929 | Apache-2.0 declared |
| Qwen3-VL 8B Instruct 4-bit | `mlx-community/Qwen3-VL-8B-Instruct-4bit@defcdea7cc7a4b0858fea563cbbce171d328e457` | 5,776,630,909 | Apache-2.0 declared |
| Qwen3.8-27B 4-bit | `mlx-community/Qwen3.8-27B-4bit@b935172e4bb5dcd0543774a34748fb92422e3027` | 16,074,308,726 | Apache-2.0 declared |
| Qwen3.5-9B 4-bit (language replay) | `mlx-community/Qwen3.5-9B-MLX-4bit@938d8919941c6e7efd3c7150eff7fe9d12afa631` | 5,977,071,067 | Apache-2.0 declared |
| Shieldstral 1.0 3B INT8 (MLX) | `sahilchachra/Shieldstral-1.0-3B-INT8@accac83025f1164a388e0d704840809a4d46bffd` | 4,500,914,339 | Apache-2.0 declared |
| d1-3B (BF16, transformers) | `LiquidAI/d1-3B@05b80faf55536582ad5ffb2da7456f6a653acf71` | 6,265,040,453 | LFM Open License v1.0 declared (`LicenseRef-LFM-1.0`) |
| enguard tiny-guard 2M (Model2Vec) | `enguard/tiny-guard-2m-en-prompt-sexual-content-binary-moderation@26367b5db4ce22534b8030dbbec05a991f48712f` | 9,388,175 | MIT declared |
| enguard tiny-guard 8M (Model2Vec) | `enguard/tiny-guard-8m-en-prompt-sexual-content-binary-moderation@be2276102fc96d1877882bec97df4450d8f82f32` | 36,657,376 | MIT declared |
| enguard small-guard 32M (Model2Vec) | `enguard/small-guard-32m-en-prompt-sexual-content-binary-moderation@81b0fa010673b5b8df71b3821649c18be130058b` | 145,772,866 | MIT declared |
| uget sexual content (mBERT) | `uget/sexual_content_dection@4250d8baf806342168a0661152e2a98a890aab64` | 715,360,555 | MIT declared |
| CobuildX profanity 17M | `CobuildX-AI/cbx-indic-profanity-detector-17M@aee0ee69912ce595cb472e4ed61834a968341142` | 71,812,538 | Apache-2.0 declared |

The pinned MLX Whisper (base and large-v3-turbo) and CompVis safety-checker
repositories have undeclared licenses. Editarr downloads these artifacts on demand from their upstream
repositories when the corresponding backend is available.

Shieldstral uses a community MLX INT8 conversion of Mistral's Apache-2.0
`mistralai/Shieldstral-1.0-3B`. Editarr pins only the files `mlx_vlm.load` and the
processor read, including `chat_template.jinja`; the repository's `tekken.json` and
README are not downloaded. It needs about 5.3 GB of memory at the default 288 px
frame height; see [model-development.md](model-development.md#shieldstral) for the
evaluated prompts and thresholds.

Qwen3.8-27B uses a community 4-bit MLX conversion of the official Apache-2.0
[Qwen3.8-27B checkpoint](https://huggingface.co/Qwen/Qwen3.8-27B). Like the Qwen3-VL
8B and 4B artifacts, one cached copy serves the corresponding video detector,
scene description, and Qwen audio filter.

d1-3B is distributed by Liquid AI under the
[LFM Open License v1.0](https://huggingface.co/LiquidAI/d1-3B/blob/05b80faf55536582ad5ffb2da7456f6a653acf71/LICENSE),
which is not an OSI license: it does not license commercial use by organizations with
annual revenue of US$10 million or more. Editarr pins the weights, tokenizer, configs,
`LICENSE`, and the repository's Python model code (`modeling_d1.py`, `lfm2_vl.py`,
`hybrid.py`, `runner.py`, `prompt.py`, `api.py`). transformers runs that code with
`trust_remote_code` only from the hash-verified local artifact; it is never fetched at
inference time. The README and `.gitattributes` are not downloaded.

The sentence-level audio filters and sensitivity rules use the enguard, uget and
CobuildX classifiers above. The enguard heads are legacy `pipeline.skops` files that
Model2Vec loads with scikit-learn types only. The CobuildX repository's Python files
(`cbx_profanity.py`, `example.py`) are not downloaded: Editarr rebuilds the same network
from standard Transformers parts and loads only the pinned weights, tokenizer and configs.

## Package-supplied resources and helper binaries

- NudeNet supplies `320n.onnx` as package data and declares MIT.
- Better Profanity 0.7.0 supplies `profanity_wordlist.txt` under MIT.
- GLiN Profanity 3.4.0 supplies its multilingual `data/dictionaries/*.json` package
  data under the MIT expression declared in its distribution metadata.
- alt-profanity-check 1.9.0 supplies its `data/*.joblib` classifier data under MIT.
  These package/data notices are independently represented in the manifest and must be
  reproduced by the release SBOM.
- `imageio-ffmpeg` Python code declares BSD-2-Clause and has a separate manifest entry,
  while its bundled FFmpeg executable
  is governed separately by the FFmpeg build configuration and applicable LGPL/GPL
  obligations. The upstream bundled executable is marked `license-review-required`
  in the manifest.

## Ported code

- `scanner/pipeline/blasphemy_rules.py` is a Python port of `extension/matcher.js` from
  [NO BLASPHEMY](https://github.com/thealialexander/blasphemy-filter) at commit
  `959966444de1d6b24fe16e2e3c6e076de4275779`, copyright (c) 2026 Ali Alexander, under the
  MIT License. The license text is reproduced in the module's docstring and must be
  reproduced by the release notices.

The native macOS release replaces the `imageio-ffmpeg` binary with FFmpeg and
ffprobe built from pinned sources. It rebuilds PyAV against the same libraries
and builds OpenCV without its own FFmpeg copy.

The macOS release includes third-party notices and the corresponding source for
the bundled FFmpeg build. See [Editarr v0.1.1](https://github.com/Editarr-EDL/Editarr/releases/tag/v0.1.1).
