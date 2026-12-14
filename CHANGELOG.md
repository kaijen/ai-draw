# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.0.0] - 2026-12-14

### Breaking Changes
- The OpenRouter backend `or-draw` is replaced by `replicate-draw` (Replicate API, `black-forest-labs/flux-2-pro` by default). It needs `REPLICATE_API_TOKEN`; the Docker Compose service and the just recipe are now called `replicate-draw` as well.
- gemini-draw: default model is now `gemini-nano-banana-3` (paid tier only); the old default `gemini-2.5-flash-preview-04-17` is no longer served
- Requires `google-genai>=3.9`; gemini-draw no longer uses the deprecated `google.generativeai`

### Added
- replicate-draw: automatic upscaling when the output is smaller than `--width`/`--height` (default upscaler `nightmareai/real-esrgan`)
- gemini-draw: the same Replicate upscaling via `--width`, `--height`, `--upscaler-model`, `--upscaler-token`
- `--upscale-only` for both backends to upscale existing images without generating
- gemini-draw: `--image-size` / `-s` (env `GEMINI_IMAGE_SIZE`, per-image `image_size`) for native 1K/2K/4K/8K output
- gemini-draw: `--debug` prints the API request and response with binary data truncated
- gemini-draw: per-image `allow_text` to permit symbols and labels
- replicate-draw: `guidance_scale` and `negative_prompt` (CLI, env and per image)
- Global and per-image reference images for both backends (`--reference-images`, `GEMINI_REFERENCE_IMAGES`, `REPLICATE_REFERENCE_IMAGES`)
- Docker image is published to `ghcr.io/kaijen/ai-draw` on version tags

### Changed
- gemini-draw: aspect ratio is passed as an API parameter (`ImageConfig`) instead of a prompt hint
- gemini-draw: reference images are explicitly labeled as style references in the request
- gemini-draw: costs are computed from the token usage the API reports (input, thinking, text and image output), shown per image and as a breakdown at the end; models without known prices show token counts only
- Docker base image is Python 3.13

### Fixed
- gemini-draw silently ignored reference images (env var not wired, images not sent in the same user turn as the prompt)
- gemini-draw saved JPEG data under a `.png` name; files now get the extension of their actual format (`.jpg`)
- Docker Compose service, just recipe and shell wrappers still called the removed `or-draw`
- Docker image build failed: the publish workflow did not pass the version, the default `dev` is no valid version, and `README.md` was missing from the build

## [0.0.1] - 2026-03-12

### Added
- Python package `ai-draw` installable via pip with `gemini-draw` and `or-draw` CLI entry points
- Gemini backend with direct Google API access and token cost tracking
- OpenRouter backend supporting 100+ models (Flux, RiverFlow, etc.)
- YAML-driven batch generation with per-image model, temperature, and aspect ratio control
- Idempotent runs — existing output files are skipped automatically
- Global and per-image reference image support for style consistency
- Docker Compose setup with separate services per backend, no path translation needed
- Shell wrappers for Bash/Zsh and PowerShell (docker compose-backed)
- hatch-vcs dynamic versioning from Git tags

[Unreleased]: https://github.com/kaijen/ai-draw/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/kaijen/ai-draw/compare/v0.0.1...v1.0.0
[0.0.1]: https://github.com/kaijen/ai-draw/releases/tag/v0.0.1
