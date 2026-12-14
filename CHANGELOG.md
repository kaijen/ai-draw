# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed
- gemini-draw: default model is now `gemini-nano-banana-3`; the old default `gemini-2.5-flash-preview-04-17` is no longer available
- gemini-draw: aspect ratio is passed as an API parameter (`ImageConfig`) instead of a prompt hint
- gemini-draw: reference images are explicitly labeled as style references in the request
- gemini-draw: costs are computed from the token usage the API reports (input, thinking, text and image output) instead of a flat per-image fee, shown per image and as a breakdown at the end; models without known prices show token counts only
- Requires `google-genai>=3.9`

### Added
- gemini-draw: `--image-size` / `-s` (env `GEMINI_IMAGE_SIZE`, per-image `image_size`) for native 1K/2K/4K/8K output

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

[Unreleased]: https://github.com/kaijen/ai-draw/compare/v0.0.1...HEAD
[0.0.1]: https://github.com/kaijen/ai-draw/releases/tag/v0.0.1
